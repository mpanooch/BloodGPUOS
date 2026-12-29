// framebench: a fake single-threaded game loop. Each "frame" does a fixed amount
// of maths; we record how long each frame really took. Background load shows up
// as longer frames and spikes (stutter).
// Usage: framebench [frames=1500] [iters_per_frame=400000]
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec*1e-9;}
static int cmp(const void*a,const void*b){double x=*(double*)a,y=*(double*)b;return x<y?-1:x>y;}
int main(int c,char**v){
  int frames=c>1?atoi(v[1]):1500; long iters=c>2?atol(v[2]):400000;
  double*ft=malloc(sizeof(double)*frames); volatile double acc=1.0;
  for(int f=0;f<frames;f++){double t0=now();double a=acc;for(long i=0;i<iters;i++)a=a*1.0000001+0.0000001;acc=a;ft[f]=(now()-t0)*1e3;}
  qsort(ft,frames,sizeof(double),cmp); double s=0;for(int i=0;i<frames;i++)s+=ft[i];
  printf("frames=%d avg=%.3fms p50=%.3fms p99=%.3fms max=%.3fms\n",frames,s/frames,ft[frames/2],ft[(int)(frames*0.99)],ft[frames-1]);
  return 0;}
