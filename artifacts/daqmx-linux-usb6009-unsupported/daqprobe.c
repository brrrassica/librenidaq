#include <stdio.h>
#include <string.h>
#include <NIDAQmx.h>
int main(void){
  char devs[256]; devs[0]=0;
  int32 e = DAQmxGetSysDevNames(devs, 256);
  printf("GetSysDevNames rc=%d err=%ld names=[%s]\n", e, (long)DAQmxGetExtendedErrorInfo, devs);
  e = DAQmxCreateTask("probe", (TaskHandle*)0);
  printf("CreateTask null rc=%d\n", e);
  char buf[2048]; buf[0]=0;
  DAQmxGetErrorString(e==0?-200220:e, buf, 2048);
  printf("errstring: %s\n", buf);
  return 0;
}
