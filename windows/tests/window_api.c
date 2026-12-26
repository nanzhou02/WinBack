/* Linux-only User32 substitute for testing the production Grant class.
 * Handles 11 and 22 are top levels of this test process. 33 has a different
 * class. 44 is an optional owned popup, and 55 belongs to another process.
 * No real display is opened and no input functions are provided. */
#include <stdint.h>
#include <unistd.h>

static int scenario;
static int selected, replaced;

void SetScenario(int mode) { scenario = mode; selected = replaced = 0; }
int Replaced(void) { return replaced; }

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
    return h != 44 || scenario == 2 || scenario == 3 || scenario == 7 || scenario >= 30;
}

int GetWindowThreadProcessId(intptr_t h, int *pid) {
    *pid = (h == 55 || (h == 44 && (scenario == 3 || scenario == 38))) ? getpid() + 1000 : getpid();
    return 1;
}

intptr_t GetWindow(intptr_t h, unsigned int relation) {
    if (h == 44 && relation == 5 && scenario == 31) return 33;
    if (relation != 4) return 0;
    if (h == 44) return 11;
    if (h == 11 && scenario == 4) return 33;
    return 0;
}

int GetWindowText(intptr_t h, uint16_t *out, int size) {
    if (h == 44 && scenario >= 30 && scenario != 32) return write_name(out, size, "");
    const char *name = h == 11 ? (scenario == 1 ? "Renamed" : "Document")
        : h == 44 ? "Notice" : h == 22 && scenario == 6 ? "" : "Other";
    return write_name(out, size, name);
}

int GetClassName(intptr_t h, uint16_t *out, int size) {
    if (h == 44 && scenario >= 30 && scenario != 33) return write_name(out, size, "popupshadow");
    const char *cls = h == 33 ? "Edit" : h == 44 ? (scenario == 7 ? "#32768" : "#32770")
        : h == 11 && scenario == 5 ? "Changed" : "Editor";
    return write_name(out, size, cls);
}

int GetWindowLongW(intptr_t h, int index) {
    if (h == 44 && scenario >= 30) {
        if (index == -16) return scenario == 34 ? 0x94000000 : 0x9C000000;
        if (index == -20) return scenario == 35 ? 0x08080080 : scenario == 36 ? 0x800A0 : 0x080800A0;
    }
    if (h != 33 || index != -16) return 0;
    return 0x40000000 | (scenario == 10 ? 0 : 4) | (scenario == 11 ? 0x20 : 0) |
        (scenario == 12 || (scenario == 23 && selected) ? 0x800 : 0) |
        (scenario == 13 ? 8 : 0) | (scenario == 24 ? 0x2000 : 0);
}
int IsWindowUnicode(intptr_t h) { return scenario != 14; }
int IsWindowEnabled(intptr_t h) {
    if (h == 44 && scenario >= 30) return scenario == 37;
    return scenario != 15;
}
intptr_t GetParent(intptr_t h) { return h == 33 && scenario != 16 ? 11 : 22; }
extern intptr_t WeixinMessage(uint32_t, intptr_t, intptr_t, uint32_t, uint32_t);
intptr_t SendMessageTimeoutW(intptr_t h, uint32_t msg, intptr_t w, intptr_t l,
                             uint32_t flags, uint32_t timeout, intptr_t *result) {
    if (h==999) return WeixinMessage(msg,w,l,flags,timeout);
    if (h != 33 || flags != 0x23 || timeout != 1200 || scenario == 17) return 0;
    *result = 0;
    switch (msg) {
        case 0xd5: *result = scenario == 18 || (scenario == 22 && selected) ? 2 : 1024; break;
        case 0x0e: *result = 3; break;
        case 0x0d: *result = write_name((uint16_t *)l, (int)w,
                        selected && scenario == 19 ? "new" : "old"); break;
        case 0xb1: selected = w == 0 && l == -1; break;
        case 0xb0: *result = selected && scenario != 20 ? 3 << 16 : 0; break;
        case 0xc2:
            if (!selected || w != 1 || !l || *(uint16_t *)l != 'N') return 0;
            replaced++;
            break;
        default: return 0;
    }
    return 1;
}
