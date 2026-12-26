/* Linux-only User32 substitute for testing the production Grant class.
 * Handles 11 and 22 are top levels of this test process. 33 has a different
 * class. 44 is an optional owned popup, and 55 belongs to another process.
 * No real display is opened and no input functions are provided. */
#include <stdint.h>
#include <unistd.h>

static int scenario;

void SetScenario(int mode) { scenario = mode; }

static int write_name(uint16_t *out, int size, const char *value) {
    int n = 0;
    while (n + 1 < size && value[n]) {
        out[n] = (uint16_t)value[n];
        ++n;
    }
    if (size > 0) out[n] = 0;
    return n;
}

int EnumWindows(int (*visit)(intptr_t, intptr_t), intptr_t param) {
    const int handles[] = {22, 55, 44, 33, 11};
    for (int i = 0; i < 5; ++i)
        if (!visit(handles[i], param)) return 0;
    return scenario != 9;
}

int IsWindowVisible(intptr_t h) {
    if (h == 11 && scenario == 8) return 0;
    return h != 44 || scenario == 2 || scenario == 3 || scenario == 7;
}

int GetWindowThreadProcessId(intptr_t h, int *pid) {
    *pid = (h == 55 || (h == 44 && scenario == 3)) ? getpid() + 1000 : getpid();
    return 1;
}

intptr_t GetWindow(intptr_t h, unsigned int relation) {
    if (relation != 4) return 0;
    if (h == 44) return 11;
    if (h == 11 && scenario == 4) return 33;
    return 0;
}

int GetWindowText(intptr_t h, uint16_t *out, int size) {
    const char *name = h == 11 ? (scenario == 1 ? "Renamed" : "Document")
        : h == 44 ? "Notice" : h == 22 && scenario == 6 ? "" : "Other";
    return write_name(out, size, name);
}

int GetClassName(intptr_t h, uint16_t *out, int size) {
    const char *cls = h == 33 ? "Edit" : h == 44 ? (scenario == 7 ? "#32768" : "#32770")
        : h == 11 && scenario == 5 ? "Changed" : "Editor";
    return write_name(out, size, cls);
}

int GetWindowLongW(intptr_t h, int index) { return h == 33 && index == -16 ? 4 : 0; }
