// Same Linux clock IDs and order as Meter.capture. No retries or correction.
#define _POSIX_C_SOURCE 200809L
#include <time.h>
#include <stdint.h>
int stamps(int64_t *values) {
  struct timespec v[4];
  if (clock_gettime(CLOCK_MONOTONIC, &v[0]) != 0 ||
      clock_gettime(CLOCK_REALTIME, &v[1]) != 0 ||
      clock_gettime(CLOCK_BOOTTIME, &v[2]) != 0 ||
      clock_gettime(CLOCK_MONOTONIC, &v[3]) != 0)
    return -1;
  for (int i=0; i<4; i++)
    values[i]=(int64_t)v[i].tv_sec*1000000000LL+v[i].tv_nsec;
  return 0;
}
