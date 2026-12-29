// gpuos v1 — a GPU job system that feeds itself.
//
// A persistent kernel runs a task queue that lives in GPU memory. Tasks create
// more tasks on the GPU, so a whole game frame (update entities -> check what's
// on screen -> start next frame) runs with zero CPU involvement and zero PCIe
// traffic. The CPU launches it once and waits.
//
// Queue: a ticket-based multi-producer / multi-consumer ring. Each slot has a
// sequence number: producer with ticket i waits for seq == i, writes, sets
// seq = i+1; consumer with ticket i waits for seq == i+1, reads, sets seq = i+cap.
//
// Build: nvcc -O2 -arch=sm_89 -fmad=false -o jobs jobs.cu
// Run:   ./jobs [entities=1048576] [frames=1000] [chunks=256]

#include <cuda_runtime.h>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
  fprintf(stderr, "CUDA error %s at %s:%d\n", cudaGetErrorString(e), __FILE__, __LINE__); exit(1); } } while (0)

enum Op : int { OP_EXIT = 0, OP_FRAME_BEGIN = 1, OP_UPDATE = 2, OP_CULL = 3, OP_FRAME_END = 4 };

struct Task { int op, frame, chunk, pad; };
struct Slot { Task t; unsigned long long seq; };

struct Sim {
  float *x, *y, *vx, *vy;
  int n, chunks, frames;
  int *rem_update, *rem_cull, *visible;  // per-frame counters
};

static constexpr float DT = 0.004f;
static constexpr int THREADS = 256;

__device__ unsigned long long g_head, g_tail, g_tasks_run;
__device__ int g_abort;

// ---- shared simulation math (used by GPU job system, GPU baseline and CPU check) ----
__host__ __device__ inline void step1(float& p, float& v) {
  p = p + v * DT;
  if (p < 0.f) { p = -p; v = -v; }
  if (p > 1.f) { p = 2.f - p; v = -v; }
}
__host__ __device__ inline int on_screen(float x, float y) {
  return x >= 0.25f && x <= 0.75f && y >= 0.25f && y <= 0.75f;
}

__device__ __forceinline__ unsigned long long gtimer() {
  unsigned long long t; asm volatile("mov.u64 %0, %%globaltimer;" : "=l"(t)); return t;
}
__device__ __forceinline__ unsigned long long vload(unsigned long long* p) {
  return *(volatile unsigned long long*)p;
}

struct Q { Slot* s; unsigned cap; unsigned long long deadline; };

__device__ bool push(const Q& q, Task t) {
  unsigned long long i = atomicAdd(&g_tail, 1ULL);
  Slot* sl = &q.s[i % q.cap];
  while (vload(&sl->seq) != i) {
    if (*(volatile int*)&g_abort) return false;
    if (gtimer() > q.deadline) { atomicExch(&g_abort, 1); return false; }
  }
  volatile Task* vt = &sl->t;
  vt->op = t.op; vt->frame = t.frame; vt->chunk = t.chunk;
  __threadfence();
  atomicExch(&sl->seq, i + 1);
  return true;
}

__device__ bool pop(const Q& q, Task& out) {
  unsigned long long i = atomicAdd(&g_head, 1ULL);
  Slot* sl = &q.s[i % q.cap];
  while (vload(&sl->seq) != i + 1) {
    if (*(volatile int*)&g_abort) return false;
    if (gtimer() > q.deadline) { atomicExch(&g_abort, 1); return false; }
    __nanosleep(32);
  }
  __threadfence();
  volatile Task* vt = &sl->t;
  out.op = vt->op; out.frame = vt->frame; out.chunk = vt->chunk;
  atomicExch(&sl->seq, i + q.cap);
  return true;
}

__global__ void init_queue(Slot* s, unsigned cap) {
  for (unsigned i = blockIdx.x * blockDim.x + threadIdx.x; i < cap; i += gridDim.x * blockDim.x) s[i].seq = i;
}

__device__ void update_chunk(const Sim& s, int c) {
  int per = (s.n + s.chunks - 1) / s.chunks, lo = c * per, hi = min(s.n, lo + per);
  for (int i = lo + threadIdx.x; i < hi; i += blockDim.x) {
    float x = s.x[i], y = s.y[i], vx = s.vx[i], vy = s.vy[i];
    step1(x, vx); step1(y, vy);
    s.x[i] = x; s.y[i] = y; s.vx[i] = vx; s.vy[i] = vy;
  }
}

__device__ int cull_chunk(const Sim& s, int c) {
  __shared__ int cnt;
  if (threadIdx.x == 0) cnt = 0;
  __syncthreads();
  int per = (s.n + s.chunks - 1) / s.chunks, lo = c * per, hi = min(s.n, lo + per), mine = 0;
  for (int i = lo + threadIdx.x; i < hi; i += blockDim.x) mine += on_screen(s.x[i], s.y[i]);
  atomicAdd(&cnt, mine);
  __syncthreads();
  return cnt;
}

__global__ void job_system(Q q, Sim s) {
  __shared__ Task st;
  __shared__ int ok, last;

  if (blockIdx.x == 0 && threadIdx.x == 0) push(q, Task{OP_FRAME_BEGIN, 0, 0, 0});

  while (true) {
    if (threadIdx.x == 0) ok = pop(q, st);
    __syncthreads();
    if (!ok || st.op == OP_EXIT) break;
    const Task t = st;
    __syncthreads();

    switch (t.op) {
      case OP_FRAME_BEGIN:
        if (threadIdx.x == 0) {
          s.rem_update[t.frame] = s.chunks;
          s.rem_cull[t.frame] = s.chunks;
          s.visible[t.frame] = 0;
          __threadfence();
        }
        __syncthreads();
        for (int c = threadIdx.x; c < s.chunks; c += blockDim.x) push(q, Task{OP_UPDATE, t.frame, c, 0});
        break;

      case OP_UPDATE:
        update_chunk(s, t.chunk);
        __syncthreads();
        if (threadIdx.x == 0) { __threadfence(); last = atomicSub(&s.rem_update[t.frame], 1) == 1; }
        __syncthreads();
        if (last) { __threadfence(); for (int c = threadIdx.x; c < s.chunks; c += blockDim.x) push(q, Task{OP_CULL, t.frame, c, 0}); }
        break;

      case OP_CULL: {
        int cnt = cull_chunk(s, t.chunk);
        if (threadIdx.x == 0) {
          atomicAdd(&s.visible[t.frame], cnt);
          __threadfence();
          if (atomicSub(&s.rem_cull[t.frame], 1) == 1) push(q, Task{OP_FRAME_END, t.frame, 0, 0});
        }
        break;
      }

      case OP_FRAME_END:
        if (threadIdx.x == 0) {
          if (t.frame + 1 < s.frames) push(q, Task{OP_FRAME_BEGIN, t.frame + 1, 0, 0});
          else for (unsigned b = 0; b < gridDim.x; ++b) push(q, Task{OP_EXIT, 0, 0, 0});
        }
        break;
    }
    if (threadIdx.x == 0) atomicAdd(&g_tasks_run, 1ULL);
    __syncthreads();
  }
}

// ---- v1.1: one queue per worker block + work stealing ----
// Each worker pushes/pops its own ring; idle workers steal from random others.
// Pops are non-blocking (CAS on head), so nobody waits on a ticket for work
// that may never come, and there is no single global head every block fights over.
static constexpr unsigned QCAP = 1024;
struct WQ { Slot* s; unsigned long long *head, *tail; int W; unsigned long long deadline; };
__device__ int g_exit;

__device__ bool wpush(const WQ& q, int w, Task t) {
  unsigned long long i = atomicAdd(&q.tail[w], 1ULL);
  Slot* sl = &q.s[(size_t)w * QCAP + i % QCAP];
  while (vload(&sl->seq) != i) {
    if (*(volatile int*)&g_abort) return false;
    if (gtimer() > q.deadline) { atomicExch(&g_abort, 1); return false; }
  }
  volatile Task* vt = &sl->t;
  vt->op = t.op; vt->frame = t.frame; vt->chunk = t.chunk;
  __threadfence();
  atomicExch(&sl->seq, i + 1);
  return true;
}

__device__ bool wtrypop(const WQ& q, int w, Task& out) {
  while (true) {
    unsigned long long h = vload(&q.head[w]);
    Slot* sl = &q.s[(size_t)w * QCAP + h % QCAP];
    long long d = (long long)(vload(&sl->seq) - (h + 1));
    if (d < 0) return false;          // empty
    if (d > 0) continue;              // our view of head is stale; retry
    if (atomicCAS(&q.head[w], h, h + 1) == h) {
      __threadfence();
      volatile Task* vt = &sl->t;
      out.op = vt->op; out.frame = vt->frame; out.chunk = vt->chunk;
      atomicExch(&sl->seq, h + QCAP);
      return true;
    }
  }
}

__global__ void init_wqueues(Slot* s, size_t total) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < total; i += (size_t)gridDim.x * blockDim.x)
    s[i].seq = i % QCAP;
}

__global__ void job_system2(WQ q, Sim s) {
  __shared__ Task st;
  __shared__ int got, last;
  const int me = blockIdx.x;
  unsigned rng = me * 2654435761u + 12345u;

  if (me == 0 && threadIdx.x == 0) wpush(q, 0, Task{OP_FRAME_BEGIN, 0, 0, 0});

  while (true) {
    if (threadIdx.x == 0) {
      got = 0;
      unsigned sleep = 32;
      while (true) {
        if (wtrypop(q, me, st)) { got = 1; break; }
        bool stole = false;
        for (int k = 0; k < 4 && !stole; ++k) {
          rng = rng * 1664525u + 1013904223u;
          int v = (rng >> 8) % q.W;
          if (v != me) stole = wtrypop(q, v, st);
        }
        if (stole) { got = 1; break; }
        if (*(volatile int*)&g_exit || *(volatile int*)&g_abort) break;
        if (gtimer() > q.deadline) { atomicExch(&g_abort, 1); break; }
        __nanosleep(sleep);
        if (sleep < 256) sleep <<= 1;
      }
    }
    __syncthreads();
    if (!got) break;
    const Task t = st;
    __syncthreads();

    switch (t.op) {
      case OP_FRAME_BEGIN:
        if (threadIdx.x == 0) {
          s.rem_update[t.frame] = s.chunks;
          s.rem_cull[t.frame] = s.chunks;
          s.visible[t.frame] = 0;
          __threadfence();
        }
        __syncthreads();
        for (int c = threadIdx.x; c < s.chunks; c += blockDim.x) wpush(q, c % q.W, Task{OP_UPDATE, t.frame, c, 0});
        break;

      case OP_UPDATE:
        update_chunk(s, t.chunk);
        __syncthreads();
        if (threadIdx.x == 0) { __threadfence(); last = atomicSub(&s.rem_update[t.frame], 1) == 1; }
        __syncthreads();
        if (last) { __threadfence(); for (int c = threadIdx.x; c < s.chunks; c += blockDim.x) wpush(q, c % q.W, Task{OP_CULL, t.frame, c, 0}); }
        break;

      case OP_CULL: {
        int cnt = cull_chunk(s, t.chunk);
        if (threadIdx.x == 0) {
          atomicAdd(&s.visible[t.frame], cnt);
          __threadfence();
          if (atomicSub(&s.rem_cull[t.frame], 1) == 1) wpush(q, me, Task{OP_FRAME_END, t.frame, 0, 0});
        }
        break;
      }

      case OP_FRAME_END:
        if (threadIdx.x == 0) {
          if (t.frame + 1 < s.frames) wpush(q, me, Task{OP_FRAME_BEGIN, t.frame + 1, 0, 0});
          else atomicExch(&g_exit, 1);
        }
        break;
    }
    if (threadIdx.x == 0) atomicAdd(&g_tasks_run, 1ULL);
    __syncthreads();
  }
}

// ---- v1.2: no queue at all. One kernel loops over frames; every block takes a
// fixed share of chunks; a GPU-wide barrier separates the steps. ----
// Hand-written grid barrier. Safe because the kernel is started with
// cudaLaunchCooperativeKernel, which guarantees every block is resident at once.
__device__ unsigned g_bar_count, g_bar_gen;
__device__ void grid_sync() {
  __syncthreads();
  if (threadIdx.x == 0) {
    unsigned gen = *(volatile unsigned*)&g_bar_gen;
    __threadfence();
    if (atomicAdd(&g_bar_count, 1u) == gridDim.x - 1) {
      g_bar_count = 0;
      __threadfence();
      atomicAdd(&g_bar_gen, 1u);
    } else {
      while (*(volatile unsigned*)&g_bar_gen == gen) {}
    }
    __threadfence();
  }
  __syncthreads();
}

__global__ void frame_loop(Sim s) {
  for (int f = 0; f < s.frames; ++f) {
    for (int c = blockIdx.x; c < s.chunks; c += gridDim.x) { update_chunk(s, c); __syncthreads(); }
    grid_sync();
    for (int c = blockIdx.x; c < s.chunks; c += gridDim.x) {
      int cnt = cull_chunk(s, c);
      if (threadIdx.x == 0) atomicAdd(&s.visible[f], cnt);
      __syncthreads();
    }
    grid_sync();
  }
}

// ---- baseline: CPU launches two kernels per frame ----
__global__ void k_update(Sim s) { update_chunk(s, blockIdx.x); }
__global__ void k_cull(Sim s, int f) {
  int cnt = cull_chunk(s, blockIdx.x);
  if (threadIdx.x == 0) atomicAdd(&s.visible[f], cnt);
}

__global__ void read_gtimer(unsigned long long* o) { *o = gtimer(); }

// ---- host ----
struct Buffers { float *x, *y, *vx, *vy; int *ru, *rc, *vis; };

static Sim make_sim(Buffers& b, int n, int chunks, int frames) {
  return Sim{b.x, b.y, b.vx, b.vy, n, chunks, frames, b.ru, b.rc, b.vis};
}

static void upload(Buffers& b, const std::vector<float>* h, int n, int frames) {
  CK(cudaMemcpy(b.x, h[0].data(), n * 4, cudaMemcpyHostToDevice));
  CK(cudaMemcpy(b.y, h[1].data(), n * 4, cudaMemcpyHostToDevice));
  CK(cudaMemcpy(b.vx, h[2].data(), n * 4, cudaMemcpyHostToDevice));
  CK(cudaMemcpy(b.vy, h[3].data(), n * 4, cudaMemcpyHostToDevice));
  CK(cudaMemset(b.vis, 0, frames * 4));
}

int main(int argc, char** argv) {
  const int n = argc > 1 ? atoi(argv[1]) : 1 << 20;
  const int frames = argc > 2 ? atoi(argv[2]) : 1000;
  const int chunks = argc > 3 ? atoi(argv[3]) : 256;
  const unsigned cap = 1 << 16;
  if (chunks * 2 >= (int)cap) { fprintf(stderr, "too many chunks\n"); return 1; }

  cudaDeviceProp p; CK(cudaGetDeviceProperties(&p, 0));
  int per_sm = 0; CK(cudaOccupancyMaxActiveBlocksPerMultiprocessor(&per_sm, job_system, THREADS, 0));
  const int workers = argc > 4 ? atoi(argv[4]) : p.multiProcessorCount * per_sm;
  printf("GPU: %s | %d entities, %d frames, %d chunks/frame, %d resident worker blocks\n\n",
         p.name, n, frames, chunks, workers);

  // initial state
  std::vector<float> h[4];
  for (auto& v : h) v.resize(n);
  srand(1234);
  for (int i = 0; i < n; ++i) {
    h[0][i] = rand() / (float)RAND_MAX; h[1][i] = rand() / (float)RAND_MAX;
    h[2][i] = (rand() / (float)RAND_MAX - 0.5f); h[3][i] = (rand() / (float)RAND_MAX - 0.5f);
  }

  Buffers b;
  CK(cudaMalloc(&b.x, n * 4)); CK(cudaMalloc(&b.y, n * 4)); CK(cudaMalloc(&b.vx, n * 4)); CK(cudaMalloc(&b.vy, n * 4));
  CK(cudaMalloc(&b.ru, frames * 4)); CK(cudaMalloc(&b.rc, frames * 4)); CK(cudaMalloc(&b.vis, frames * 4));
  Slot* slots; CK(cudaMalloc(&slots, sizeof(Slot) * cap));
  Sim sim = make_sim(b, n, chunks, frames);
  cudaEvent_t e0, e1; CK(cudaEventCreate(&e0)); CK(cudaEventCreate(&e1));
  float ms;

  // ---- A: baseline, CPU launches 2 kernels per frame, no per-frame wait ----
  upload(b, h, n, frames);
  k_update<<<chunks, THREADS>>>(sim); CK(cudaDeviceSynchronize());  // warm-up
  upload(b, h, n, frames);
  CK(cudaEventRecord(e0));
  for (int f = 0; f < frames; ++f) { k_update<<<chunks, THREADS>>>(sim); k_cull<<<chunks, THREADS>>>(sim, f); }
  CK(cudaEventRecord(e1)); CK(cudaEventSynchronize(e1)); CK(cudaEventElapsedTime(&ms, e0, e1));
  double fps_a = frames / (ms / 1e3);
  std::vector<float> xa(n), ya(n); std::vector<int> va(frames);
  CK(cudaMemcpy(xa.data(), b.x, n * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(ya.data(), b.y, n * 4, cudaMemcpyDeviceToHost));
  CK(cudaMemcpy(va.data(), b.vis, frames * 4, cudaMemcpyDeviceToHost));

  // ---- B: baseline, CPU waits each frame to read the on-screen count ----
  upload(b, h, n, frames);
  int vis_now;
  auto t0 = std::chrono::steady_clock::now();
  for (int f = 0; f < frames; ++f) {
    k_update<<<chunks, THREADS>>>(sim); k_cull<<<chunks, THREADS>>>(sim, f);
    CK(cudaMemcpy(&vis_now, b.vis + f, 4, cudaMemcpyDeviceToHost));
  }
  double fps_b = frames / std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();

  // ---- C: GPU job system, launched once ----
  upload(b, h, n, frames);
  unsigned long long zero = 0; int izero = 0;
  CK(cudaMemcpyToSymbol(g_head, &zero, 8)); CK(cudaMemcpyToSymbol(g_tail, &zero, 8));
  CK(cudaMemcpyToSymbol(g_tasks_run, &zero, 8)); CK(cudaMemcpyToSymbol(g_abort, &izero, 4));
  init_queue<<<64, 256>>>(slots, cap); CK(cudaDeviceSynchronize());
  // Deadline: 20 s from now in GPU globaltimer units (ns). Read the timer via a tiny kernel.
  unsigned long long* dnow; CK(cudaMalloc(&dnow, 8));
  read_gtimer<<<1, 1>>>(dnow); unsigned long long gnow; CK(cudaMemcpy(&gnow, dnow, 8, cudaMemcpyDeviceToHost));
  Q q{slots, cap, gnow + 20ULL * 1000000000ULL};

  CK(cudaEventRecord(e0));
  job_system<<<workers, THREADS>>>(q, sim);
  CK(cudaGetLastError());
  CK(cudaEventRecord(e1)); CK(cudaEventSynchronize(e1)); CK(cudaEventElapsedTime(&ms, e0, e1));
  double fps_c = frames / (ms / 1e3);
  int aborted; unsigned long long ran;
  CK(cudaMemcpyFromSymbol(&aborted, g_abort, 4)); CK(cudaMemcpyFromSymbol(&ran, g_tasks_run, 8));
  std::vector<float> xc(n), yc(n); std::vector<int> vc(frames);
  CK(cudaMemcpy(xc.data(), b.x, n * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(yc.data(), b.y, n * 4, cudaMemcpyDeviceToHost));
  CK(cudaMemcpy(vc.data(), b.vis, frames * 4, cudaMemcpyDeviceToHost));

  // ---- D: v1.1, one queue per worker + work stealing ----
  const int W = argc > 5 ? atoi(argv[5]) : workers;
  upload(b, h, n, frames);
  Slot* wslots; CK(cudaMalloc(&wslots, sizeof(Slot) * (size_t)W * QCAP));
  unsigned long long *wh, *wt;
  CK(cudaMalloc(&wh, 8 * W)); CK(cudaMalloc(&wt, 8 * W));
  CK(cudaMemset(wh, 0, 8 * W)); CK(cudaMemset(wt, 0, 8 * W));
  init_wqueues<<<64, 256>>>(wslots, (size_t)W * QCAP);
  CK(cudaMemcpyToSymbol(g_tasks_run, &zero, 8)); CK(cudaMemcpyToSymbol(g_abort, &izero, 4));
  CK(cudaMemcpyToSymbol(g_exit, &izero, 4));
  CK(cudaDeviceSynchronize());
  read_gtimer<<<1, 1>>>(dnow); CK(cudaMemcpy(&gnow, dnow, 8, cudaMemcpyDeviceToHost));
  WQ wq{wslots, wh, wt, W, gnow + 20ULL * 1000000000ULL};
  CK(cudaEventRecord(e0));
  job_system2<<<W, THREADS>>>(wq, sim);
  CK(cudaGetLastError());
  CK(cudaEventRecord(e1)); CK(cudaEventSynchronize(e1)); CK(cudaEventElapsedTime(&ms, e0, e1));
  double fps_d = frames / (ms / 1e3), ms_d = ms;
  int aborted_d; unsigned long long ran_d;
  CK(cudaMemcpyFromSymbol(&aborted_d, g_abort, 4)); CK(cudaMemcpyFromSymbol(&ran_d, g_tasks_run, 8));
  std::vector<float> xd(n), yd(n); std::vector<int> vd(frames);
  CK(cudaMemcpy(xd.data(), b.x, n * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(yd.data(), b.y, n * 4, cudaMemcpyDeviceToHost));
  CK(cudaMemcpy(vd.data(), b.vis, frames * 4, cudaMemcpyDeviceToHost));

  // ---- E: v1.2 single kernel, grid barrier between steps ----
  upload(b, h, n, frames);
  int per_sm_e = 0; CK(cudaOccupancyMaxActiveBlocksPerMultiprocessor(&per_sm_e, frame_loop, THREADS, 0));
  int WE = argc > 6 ? atoi(argv[6]) : p.multiProcessorCount * per_sm_e;
  if (WE > chunks) WE = chunks;
  void* eargs[] = {&sim};
  CK(cudaEventRecord(e0));
  CK(cudaLaunchCooperativeKernel((void*)frame_loop, WE, THREADS, eargs, 0, 0));
  CK(cudaEventRecord(e1)); CK(cudaEventSynchronize(e1)); CK(cudaEventElapsedTime(&ms, e0, e1));
  double fps_e = frames / (ms / 1e3);
  std::vector<float> xe(n), ye(n); std::vector<int> ve(frames);
  CK(cudaMemcpy(xe.data(), b.x, n * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(ye.data(), b.y, n * 4, cudaMemcpyDeviceToHost));
  CK(cudaMemcpy(ve.data(), b.vis, frames * 4, cudaMemcpyDeviceToHost));

  // ---- CPU reference ----
  std::vector<float> cx = h[0], cy = h[1], cvx = h[2], cvy = h[3]; std::vector<int> cv(frames);
  for (int f = 0; f < frames; ++f) {
    int vis = 0;
    for (int i = 0; i < n; ++i) { step1(cx[i], cvx[i]); step1(cy[i], cvy[i]); vis += on_screen(cx[i], cy[i]); }
    cv[f] = vis;
  }

  auto same = [&](const std::vector<float>& ax, const std::vector<float>& ay, const std::vector<int>& av) {
    for (int i = 0; i < n; ++i) if (ax[i] != cx[i] || ay[i] != cy[i]) return false;
    for (int f = 0; f < frames; ++f) if (av[f] != cv[f]) return false;
    return true;
  };
  bool ok_a = same(xa, ya, va), ok_c = !aborted && same(xc, yc, vc), ok_d = !aborted_d && same(xd, yd, vd), ok_e = same(xe, ye, ve);
  unsigned long long expect = (unsigned long long)frames * (2ULL * chunks + 2);

  printf("Correctness vs CPU (exact match, every entity, every frame):\n");
  printf("  baseline launches : %s\n", ok_a ? "MATCH" : "MISMATCH");
  printf("  GPU job system    : %s  (%llu tasks run, expected %llu%s)\n\n",
         ok_c ? "MATCH" : "MISMATCH", ran, expect, aborted ? ", ABORTED by safety timeout" : "");
  printf("  v1.1 per-worker   : %s  (%llu tasks run, expected %llu%s, %d workers)\n\n",
         ok_d ? "MATCH" : "MISMATCH", ran_d, expect, aborted_d ? ", ABORTED by safety timeout" : "", W);
  printf("Frames per second (simulation only, no rendering):\n");
  printf("  A  CPU launches 2 kernels/frame, never waits     : %9.0f fps\n", fps_a);
  printf("  B  CPU launches + reads a result every frame     : %9.0f fps\n", fps_b);
  printf("  C  GPU job system, CPU not involved              : %9.0f fps   (%.2fx A, %.2fx B)\n",
         fps_c, fps_c / fps_a, fps_c / fps_b);
  printf("  D  v1.1 per-worker queues + stealing             : %9.0f fps   (%.2fx A, %.2fx B, %.2fx C)\n",
         fps_d, fps_d / fps_a, fps_d / fps_b, fps_d / fps_c);
  printf("  D  tasks per second                              : %9.2f M\n", ran_d / (ms_d / 1e3) / 1e6);
  printf("  E  v1.2 one kernel + GPU-wide barrier (%3d blk) : %9.0f fps   (%.2fx A, %.2fx B, %.2fx C)  %s\n",
         WE, fps_e, fps_e / fps_a, fps_e / fps_b, fps_e / fps_c, ok_e ? "MATCH" : "MISMATCH");
  return (ok_a && ok_c && ok_d && ok_e) ? 0 : 1;
}
