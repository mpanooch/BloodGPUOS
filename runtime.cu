// gpuos v0 — a persistent-kernel runtime.
//
// One kernel is launched once and never returns until told to (or until a
// safety timeout). Each thread block is a "worker" with its own mailbox of
// task slots in pinned host memory that both CPU and GPU can see. The host
// writes a task into a slot and bumps its `ready` sequence number; the block
// polls, runs the task, writes the result and bumps `done`. No kernel launch
// per task.
//
// Build:  ~/.local/cuda-12.9/usr/local/cuda-12.9/bin/nvcc -O2 -arch=sm_89 -o runtime runtime.cu
// Run:    ./runtime [blocks=8] [threads=256]

#include <cuda_runtime.h>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
  fprintf(stderr, "CUDA error %s at %s:%d\n", cudaGetErrorString(e), __FILE__, __LINE__); exit(1); } } while (0)

enum Op : int { OP_NOP = 0, OP_VADD = 1, OP_SAXPY = 2, OP_SUM = 3, OP_EXIT = 99, OP_TIMEOUT = 100 };

struct Task {
  int op;
  int n;
  float alpha;
  float result;
  unsigned long long a, b, c;  // device pointers
  int ready;                   // host writes seq when the task is filled in
  int done;                    // GPU writes seq when the task is finished
};

static constexpr int Q = 16;  // mailbox slots per worker block
#ifndef SLEEP_CAP
#define SLEEP_CAP 2048  // max idle sleep in ns: lower = faster response, more PCIe polling
#endif

__device__ __forceinline__ unsigned long long gtimer() {
  unsigned long long t;
  asm volatile("mov.u64 %0, %%globaltimer;" : "=l"(t));
  return t;
}

__global__ void runtime_kernel(volatile Task* q, unsigned long long max_ns, unsigned long long* served) {
  __shared__ int s_op, s_n;
  __shared__ float s_alpha;
  __shared__ float* s_a;
  __shared__ float* s_b;
  __shared__ float* s_c;
  __shared__ float red[1024];

  const int b = blockIdx.x;
  const unsigned long long t0 = gtimer();
  unsigned k = 0;

  while (true) {
    volatile Task* t = &q[b * Q + (k % Q)];
    const int expect = (int)k + 1;

    if (threadIdx.x == 0) {
      int op;
      unsigned sleep = 32;
      while (true) {
        if (t->ready == expect) { __threadfence_system(); op = t->op; break; }
        if (gtimer() - t0 > max_ns) { op = OP_TIMEOUT; break; }
        __nanosleep(sleep);
        if (sleep < SLEEP_CAP) sleep <<= 1;  // back off while idle, stay quick while busy
      }
      s_op = op;
      if (op != OP_TIMEOUT) {
        s_n = t->n;
        s_alpha = t->alpha;
        s_a = (float*)t->a;
        s_b = (float*)t->b;
        s_c = (float*)t->c;
      }
    }
    __syncthreads();
    const int op = s_op;
    if (op == OP_TIMEOUT) break;

    float result = 0.f;
    const int n = s_n;
    if (op == OP_VADD) {
      for (int i = threadIdx.x; i < n; i += blockDim.x) s_c[i] = s_a[i] + s_b[i];
    } else if (op == OP_SAXPY) {
      const float al = s_alpha;
      for (int i = threadIdx.x; i < n; i += blockDim.x) s_c[i] = al * s_a[i] + s_b[i];
    } else if (op == OP_SUM) {
      float acc = 0.f;
      for (int i = threadIdx.x; i < n; i += blockDim.x) acc += s_a[i];
      red[threadIdx.x] = acc;
      __syncthreads();
      for (int s = blockDim.x / 2; s > 0; s >>= 1) {
        if (threadIdx.x < s) red[threadIdx.x] += red[threadIdx.x + s];
        __syncthreads();
      }
      result = red[0];
    }
    __syncthreads();

    if (threadIdx.x == 0) {
      __threadfence();          // device-memory writes visible
      t->result = result;
      __threadfence_system();   // result visible to host before done flag
      t->done = expect;
      atomicAdd(served, 1ULL);
    }
    __syncthreads();
    if (op == OP_EXIT) break;
    ++k;
  }
}

__global__ void tiny_kernel(float* c, const float* a, const float* b, int n) {
  for (int i = threadIdx.x; i < n; i += blockDim.x) c[i] = a[i] + b[i];
}

// ---------------- host side ----------------

struct Runtime {
  Task* q = nullptr;       // host view
  Task* q_dev = nullptr;   // device view of same memory
  int blocks;
  std::vector<unsigned> next;  // next seq per block (k)

  void init(int nb) {
    blocks = nb;
    CK(cudaHostAlloc(&q, sizeof(Task) * nb * Q, cudaHostAllocMapped));
    memset(q, 0, sizeof(Task) * nb * Q);
    CK(cudaHostGetDevicePointer((void**)&q_dev, q, 0));
    next.assign(nb, 0);
  }

  Task& slot(int b, unsigned k) { return q[b * Q + (k % Q)]; }

  static bool wait_flag(volatile int* f, int v, double timeout_s = 10.0) {
    auto t0 = std::chrono::steady_clock::now();
    while (*f != v) {
      if (std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() > timeout_s) return false;
    }
    std::atomic_thread_fence(std::memory_order_acquire);
    return true;
  }

  // Returns the seq number to wait on.
  int submit(int b, int op, int n = 0, float alpha = 0, float* a = nullptr, float* bb = nullptr, float* c = nullptr) {
    unsigned k = next[b]++;
    Task& t = slot(b, k);
    if (k >= Q) {  // slot reuse: previous occupant must be finished
      if (!wait_flag(&t.done, (int)(k - Q + 1))) { fprintf(stderr, "slot reuse timeout\n"); exit(2); }
    }
    t.op = op; t.n = n; t.alpha = alpha;
    t.a = (unsigned long long)a; t.b = (unsigned long long)bb; t.c = (unsigned long long)c;
    std::atomic_thread_fence(std::memory_order_release);
    *(volatile int*)&t.ready = (int)k + 1;
    return (int)k + 1;
  }

  float wait(int b, int seq) {
    Task& t = slot(b, (unsigned)(seq - 1));
    if (!wait_flag(&t.done, seq)) { fprintf(stderr, "task timeout (block %d seq %d)\n", b, seq); exit(3); }
    return *(volatile float*)&t.result;
  }
};

static double now_s() {
  return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

int main(int argc, char** argv) {
  const int blocks = argc > 1 ? atoi(argv[1]) : 8;
  const int threads = argc > 2 ? atoi(argv[2]) : 256;
  CK(cudaSetDeviceFlags(cudaDeviceMapHost));

  cudaDeviceProp p; CK(cudaGetDeviceProperties(&p, 0));
  printf("GPU: %s, %d SMs. Runtime: %d worker blocks x %d threads\n", p.name, p.multiProcessorCount, blocks, threads);

  // Allocate everything before the persistent kernel starts.
  const int N = 1 << 20;
  std::vector<float> ha(N), hb(N), hc(N);
  for (int i = 0; i < N; ++i) { ha[i] = (i % 1000) * 0.001f; hb[i] = 1.0f - (i % 7) * 0.1f; }
  float *da, *db, *dc;
  CK(cudaMalloc(&da, N * 4)); CK(cudaMalloc(&db, N * 4)); CK(cudaMalloc(&dc, N * 4));
  unsigned long long* served; CK(cudaMalloc(&served, 8)); CK(cudaMemset(served, 0, 8));

  cudaStream_t ks, cs;
  CK(cudaStreamCreateWithFlags(&ks, cudaStreamNonBlocking));
  CK(cudaStreamCreateWithFlags(&cs, cudaStreamNonBlocking));

  Runtime rt; rt.init(blocks);

  // ---- Baseline first (before the persistent kernel occupies the GPU) ----
  const int LAT_ITERS = 10000;
  tiny_kernel<<<1, 256, 0, cs>>>(dc, da, db, 256); CK(cudaStreamSynchronize(cs));
  double t0 = now_s();
  for (int i = 0; i < LAT_ITERS; ++i) { tiny_kernel<<<1, 256, 0, cs>>>(dc, da, db, 256); CK(cudaStreamSynchronize(cs)); }
  double launch_us = (now_s() - t0) / LAT_ITERS * 1e6;
  const int TP_TASKS = 50000;
  t0 = now_s();
  for (int i = 0; i < TP_TASKS; ++i) tiny_kernel<<<1, 256, 0, cs>>>(dc, da, db, 256);
  CK(cudaStreamSynchronize(cs));
  double launch_tp = TP_TASKS / (now_s() - t0);

  // ---- Boot the runtime ----
  const unsigned long long MAX_NS = 30ULL * 1000000000ULL;  // safety: exits on its own after 30 s
  t0 = now_s();
  runtime_kernel<<<blocks, threads, 0, ks>>>(rt.q_dev, MAX_NS, served);
  CK(cudaGetLastError());
  // First NOP to confirm it is alive.
  rt.wait(0, rt.submit(0, OP_NOP));
  printf("Runtime booted in %.2f ms\n\n", (now_s() - t0) * 1e3);

  // ---- Correctness: copies run on another stream while the kernel keeps running ----
  CK(cudaMemcpyAsync(da, ha.data(), N * 4, cudaMemcpyHostToDevice, cs));
  CK(cudaMemcpyAsync(db, hb.data(), N * 4, cudaMemcpyHostToDevice, cs));
  CK(cudaStreamSynchronize(cs));

  bool ok = true;
  rt.wait(1 % blocks, rt.submit(1 % blocks, OP_VADD, N, 0, da, db, dc));
  CK(cudaMemcpyAsync(hc.data(), dc, N * 4, cudaMemcpyDeviceToHost, cs)); CK(cudaStreamSynchronize(cs));
  double err = 0; for (int i = 0; i < N; ++i) err = fmax(err, fabs(hc[i] - (ha[i] + hb[i])));
  printf("VADD  n=%d  max error %.2e  %s\n", N, err, err < 1e-6 ? "OK" : "FAIL"); ok &= err < 1e-6;

  rt.wait(2 % blocks, rt.submit(2 % blocks, OP_SAXPY, N, 2.5f, da, db, dc));
  CK(cudaMemcpyAsync(hc.data(), dc, N * 4, cudaMemcpyDeviceToHost, cs)); CK(cudaStreamSynchronize(cs));
  err = 0; for (int i = 0; i < N; ++i) err = fmax(err, fabs(hc[i] - (2.5f * ha[i] + hb[i])));
  printf("SAXPY n=%d  max error %.2e  %s\n", N, err, err < 1e-5 ? "OK" : "FAIL"); ok &= err < 1e-5;

  float gsum = rt.wait(3 % blocks, rt.submit(3 % blocks, OP_SUM, N, 0, da));
  double csum = 0; for (int i = 0; i < N; ++i) csum += ha[i];
  double rel = fabs(gsum - csum) / csum;
  printf("SUM   n=%d  gpu %.3f cpu %.3f  rel error %.2e  %s\n\n", N, gsum, csum, rel, rel < 1e-4 ? "OK" : "FAIL"); ok &= rel < 1e-4;

  // ---- Latency: one task at a time, round trip ----
  t0 = now_s();
  for (int i = 0; i < LAT_ITERS; ++i) rt.wait(0, rt.submit(0, OP_VADD, 256, 0, da, db, dc));
  double persist_us = (now_s() - t0) / LAT_ITERS * 1e6;

  printf("Round trip per small task (256 elements, %d tasks):\n", LAT_ITERS);
  printf("  normal launch + sync : %7.2f us\n", launch_us);
  printf("  persistent runtime   : %7.2f us   (%.1fx faster)\n\n", persist_us, launch_us / persist_us);

  // ---- Throughput: keep every worker's mailbox full ----
  std::vector<int> last(blocks, 0);
  t0 = now_s();
  for (int i = 0; i < TP_TASKS; ++i) { int b = i % blocks; last[b] = rt.submit(b, OP_VADD, 256, 0, da, db, dc); }
  for (int b = 0; b < blocks; ++b) rt.wait(b, last[b]);
  double tp = TP_TASKS / (now_s() - t0);
  printf("Throughput, %d small tasks:\n", TP_TASKS);
  printf("  normal async launches: %9.0f tasks/s\n", launch_tp);
  printf("  persistent runtime   : %9.0f tasks/s   (%d workers, %.1fx)\n", tp, blocks, tp / launch_tp);

  // ---- Shut down ----
  for (int b = 0; b < blocks; ++b) rt.submit(b, OP_EXIT);
  CK(cudaStreamSynchronize(ks));
  unsigned long long hs; CK(cudaMemcpy(&hs, served, 8, cudaMemcpyDeviceToHost));
  printf("Runtime shut down cleanly after serving %llu tasks. %s\n", hs, ok ? "All checks passed." : "SOME CHECKS FAILED.");
  return ok ? 0 : 1;
}
