/* SPDX-License-Identifier: MIT
 * Minimal C caller used to verify the shim without Python.
 * Build manually:
 *   cc -I/usr/include harness/c_probe.c -Lbuild -lnidaqmx -o build/c_probe
 *   LD_LIBRARY_PATH=build LIBRENIDAQ_LOG=artifacts/c-trace.log build/c_probe
 */
#include <stdint.h>
#include <stdio.h>

typedef void *TaskHandle;

extern int32_t DAQmxCreateTask(const char *task_name, TaskHandle *task_handle);
extern int32_t DAQmxClearTask(TaskHandle task_handle);
extern int32_t DAQmxGetErrorString(int32_t error_code, char *buffer, uint32_t size);

int main(void)
{
    TaskHandle task = NULL;
    char msg[256] = {0};
    int32_t status = DAQmxCreateTask("c-probe", &task);
    DAQmxGetErrorString(status, msg, sizeof(msg));
    printf("CreateTask status=%d task=%p msg=%s\n", status, task, msg);
    if (task != NULL) {
        status = DAQmxClearTask(task);
        printf("ClearTask status=%d\n", status);
    }
    return 0;
}
