// BloodGPUOS engine, CUDA side: a small CUDA library with a plain C interface, called from Blood (engine/main.blood).
// Entities move and bounce inside a 1000x1000 box; one kernel launch per frame.
#include <cuda_runtime.h>
#include <stdint.h>
#include <string.h>

static float *d_x = 0, *d_y = 0, *d_vx = 0, *d_vy = 0;
static uint32_t g_n = 0;

__global__ void step(float *x, float *y, float *vx, float *vy, uint32_t n, float dt) {
    uint32_t i = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= n) return;
    float px = x[i] + vx[i] * dt, py = y[i] + vy[i] * dt;
    if (px < 0.0f || px > 1000.0f) { vx[i] = -vx[i]; px = x[i]; }
    if (py < 0.0f || py > 1000.0f) { vy[i] = -vy[i]; py = y[i]; }
    x[i] = px; y[i] = py;
}

extern "C" int32_t gpuos_gpu_name(char *buf, size_t len) {
    cudaDeviceProp p;
    if (cudaGetDeviceProperties(&p, 0) != cudaSuccess) return -1;
    size_t k = strlen(p.name); if (k > len) k = len;
    memcpy(buf, p.name, k);
    return (int32_t)k;
}

extern "C" int32_t gpuos_gpu_init(const float *x, size_t nx, const float *y, size_t ny,
                                  const float *vx, size_t nvx, const float *vy, size_t nvy) {
    if (nx != ny || nx != nvx || nx != nvy || nx == 0) return -2;
    g_n = (uint32_t)nx; size_t b = nx * sizeof(float);
    if (cudaMalloc(&d_x, b) || cudaMalloc(&d_y, b) || cudaMalloc(&d_vx, b) || cudaMalloc(&d_vy, b)) return -1;
    cudaMemcpy(d_x, x, b, cudaMemcpyHostToDevice); cudaMemcpy(d_y, y, b, cudaMemcpyHostToDevice);
    cudaMemcpy(d_vx, vx, b, cudaMemcpyHostToDevice); cudaMemcpy(d_vy, vy, b, cudaMemcpyHostToDevice);
    return cudaDeviceSynchronize() == cudaSuccess ? 0 : -1;
}

// Runs `frames` frames; writes total GPU time in microseconds to *us.
extern "C" int32_t gpuos_gpu_run(uint32_t frames, float dt, double *us) {
    cudaEvent_t a, b; cudaEventCreate(&a); cudaEventCreate(&b);
    uint32_t blocks = (g_n + 255) / 256;
    cudaEventRecord(a);
    for (uint32_t f = 0; f < frames; f++) step<<<blocks, 256>>>(d_x, d_y, d_vx, d_vy, g_n, dt);
    cudaEventRecord(b); cudaEventSynchronize(b);
    float ms = 0; cudaEventElapsedTime(&ms, a, b); *us = ms * 1000.0;
    cudaEventDestroy(a); cudaEventDestroy(b);
    return cudaGetLastError() == cudaSuccess ? 0 : -1;
}

extern "C" int32_t gpuos_gpu_read(float *x, size_t nx, float *y, size_t ny) {
    if (nx != g_n || ny != g_n) return -2;
    cudaMemcpy(x, d_x, nx * sizeof(float), cudaMemcpyDeviceToHost);
    cudaMemcpy(y, d_y, ny * sizeof(float), cudaMemcpyDeviceToHost);
    return cudaGetLastError() == cudaSuccess ? 0 : -1;
}

extern "C" void gpuos_gpu_free(void) {
    cudaFree(d_x); cudaFree(d_y); cudaFree(d_vx); cudaFree(d_vy); g_n = 0;
}
