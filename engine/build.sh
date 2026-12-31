#!/bin/sh
# Builds the BloodGPUOS engine: CUDA library (nvcc) + Blood program (blood, needs Clang 16+).
# Usage: engine/build.sh   ->  engine/bloodgpu
set -eu
cd "$(dirname "$0")"
NVCC=${NVCC:-$(command -v nvcc || echo "$HOME/.local/cuda-12.9/usr/local/cuda-12.9/bin/nvcc")}
BLOOD=${BLOOD:-$(command -v blood || echo "$HOME/.blood/bin/blood")}
ARCH=${CUDA_ARCH:-sm_89}
[ -x "$NVCC" ] || { echo "nvcc not found (set NVCC=/path/to/nvcc)" >&2; exit 1; }
[ -x "$BLOOD" ] || { echo "blood not found: see https://github.com/anomalyco/blood (set BLOOD=...)" >&2; exit 1; }
command -v clang >/dev/null || { echo "Blood needs Clang 16+: sudo apt install clang lld" >&2; exit 1; }
CUDA_LIB=$(dirname "$(dirname "$NVCC")")/lib64
mkdir -p vendor/lib build
# --fmad=false keeps GPU float maths identical to the CPU version, so results can be compared exactly
"$NVCC" -O3 -arch="$ARCH" --fmad=false -Xcompiler -fPIC -c cuda/gpuos_gpu.cu -o build/gpuos_gpu.o
rm -f vendor/lib/libgpuos_gpu.a && ar rcs vendor/lib/libgpuos_gpu.a build/gpuos_gpu.o
cp "$CUDA_LIB/libcudart_static.a" vendor/lib/
"$BLOOD" build -o bloodgpu
echo "built engine/bloodgpu"
