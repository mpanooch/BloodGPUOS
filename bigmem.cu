// gpuos: can the GPU use this PC's system RAM as extra memory?
//
// Measures read speed of one GPU kernel over:
//   1. VRAM (cudaMalloc)                         — the fast baseline
//   2. Pinned system RAM, mapped (zero-copy)     — GPU reads RAM directly over PCIe
//   3. Managed memory BIGGER than VRAM           — CUDA pages data between RAM and VRAM
//      a) default (pages migrate on demand)
//      b) advised: live in RAM, GPU reads it in place
//
// Build: nvcc -O2 -arch=sm_89 -o bigmem bigmem.cu
// Run:   ./bigmem [oversubscribe_GB=20]

#include <cuda_runtime.h>
#include <cstdio>
#include <cstdlib>

#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { \
  fprintf(stderr, "CUDA error %s at %s:%d\n", cudaGetErrorString(e), __FILE__, __LINE__); exit(1); } } while (0)

typedef unsigned int u32;
typedef unsigned long long u64;

__global__ void fill(u32* p, size_t n) {
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n; i += (size_t)gridDim.x * blockDim.x)
    p[i] = (u32)(i & 0xFF);
}

__global__ void sum(const uint4* p, size_t n4, u64* out) {
  u64 acc = 0;
  for (size_t i = blockIdx.x * (size_t)blockDim.x + threadIdx.x; i < n4; i += (size_t)gridDim.x * blockDim.x) {
    uint4 v = p[i]; acc += (u64)v.x + v.y + v.z + v.w;
  }
  for (int o = 16; o > 0; o >>= 1) acc += __shfl_down_sync(0xffffffff, acc, o);
  if ((threadIdx.x & 31) == 0) atomicAdd(out, acc);
}

static u64 expected(size_t n) {  // sum of (i & 0xFF) for i < n
  u64 full = n / 256, rem = n % 256;
  return full * (255ULL * 256 / 2) + rem * (rem - 1) / 2;
}

static void measure(const char* name, u32* p, size_t bytes, int blocks, int passes = 2) {
  size_t n = bytes / 4;
  u64* d; CK(cudaMalloc(&d, 8));
  cudaEvent_t a, b; CK(cudaEventCreate(&a)); CK(cudaEventCreate(&b));
  for (int k = 0; k < passes; ++k) {
    CK(cudaMemset(d, 0, 8));
    CK(cudaEventRecord(a));
    sum<<<blocks, 256>>>((const uint4*)p, n / 4, d);
    CK(cudaEventRecord(b)); CK(cudaEventSynchronize(b));
    float ms; CK(cudaEventElapsedTime(&ms, a, b));
    u64 got; CK(cudaMemcpy(&got, d, 8, cudaMemcpyDeviceToHost));
    printf("  %-44s pass %d: %6.1f GB in %7.1f ms = %7.1f GB/s  %s\n", name, k + 1, bytes / 1e9, ms,
           bytes / 1e9 / (ms / 1e3), got == expected(n) ? "correct" : "WRONG");
  }
  CK(cudaFree(d));
}

int main(int argc, char** argv) {
  const double big_gb = argc > 1 ? atof(argv[1]) : 20.0;
  CK(cudaSetDeviceFlags(cudaDeviceMapHost));
  cudaDeviceProp p; CK(cudaGetDeviceProperties(&p, 0));
  size_t vfree, vtot; CK(cudaMemGetInfo(&vfree, &vtot));
  int blocks = p.multiProcessorCount * 8;
  printf("GPU: %s | VRAM %.1f GB total, %.1f GB free | managed oversubscription supported: %s\n\n",
         p.name, vtot / 1e9, vfree / 1e9, p.concurrentManagedAccess ? "yes" : "no");

  const size_t S = 4ULL << 30;  // 4 GiB for the simple tests

  printf("1) VRAM\n");
  u32* v; CK(cudaMalloc(&v, S)); fill<<<blocks, 256>>>(v, S / 4); CK(cudaDeviceSynchronize());
  measure("cudaMalloc 4 GiB", v, S, blocks); CK(cudaFree(v));

  printf("\n2) Pinned system RAM, GPU reads it directly (zero-copy)\n");
  u32* h; CK(cudaHostAlloc(&h, S, cudaHostAllocMapped));
  for (size_t i = 0; i < S / 4; ++i) h[i] = (u32)(i & 0xFF);
  u32* hd; CK(cudaHostGetDevicePointer((void**)&hd, h, 0));
  measure("pinned host 4 GiB", hd, S, blocks); CK(cudaFreeHost(h));

  const size_t B = (size_t)(big_gb * (1ULL << 30)) & ~(size_t)0xFFFF;
  printf("\n3) Managed memory, %.1f GiB = %.1fx the free VRAM\n", B / (double)(1ULL << 30), B / (double)vfree);
  u32* m; CK(cudaMallocManaged(&m, B));
  fill<<<blocks, 256>>>(m, B / 4); CK(cudaDeviceSynchronize());
  measure("a) default: pages migrate on demand", m, B, blocks);
  int dev = 0;
  cudaMemLocation cpu{cudaMemLocationTypeHost, 0}, gpu{cudaMemLocationTypeDevice, dev};
  CK(cudaMemAdvise(m, B, cudaMemAdviseSetPreferredLocation, cpu));
  CK(cudaMemAdvise(m, B, cudaMemAdviseSetAccessedBy, gpu));
  CK(cudaMemPrefetchAsync(m, B, cpu, 0)); CK(cudaDeviceSynchronize());
  measure("b) advised: stays in RAM, GPU reads in place", m, B, blocks);
  CK(cudaFree(m));
  printf("\nDone. All memory released.\n");
  return 0;
}
