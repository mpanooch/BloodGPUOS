// hog: burns one CPU thread for N seconds (test background load only).
#include <stdlib.h>
#include <time.h>
int main(int c,char**v){double secs=c>1?atof(v[1]):10;time_t end=time(0)+(time_t)secs;volatile double x=1;while(time(0)<end)for(int i=0;i<1000000;i++)x=x*1.0000001;return 0;}
