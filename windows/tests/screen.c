#include <stdint.h>
typedef struct {int x,y;} pixel;
int ClientToScreen(intptr_t hwnd,pixel *p) {if(hwnd!=999 || !p)return 0;p->x+=100;p->y+=53;return 1;}

// A fixed, in-memory client at (100,53). Count all attempts, even malformed
// ones, so an extra message, retry, wrong handle or wrong order fails the test.
static int wx_scenario, wx_count, wx_malformed;
void WeixinScenario(int mode) { wx_scenario=mode; wx_count=wx_malformed=0; }
int WeixinMessages(void) { return wx_malformed ? -1 : wx_count; }
int ScreenToClient(intptr_t hwnd, pixel *p) {
    if (hwnd!=999 || !p || wx_scenario==1) return 0;
    p->x-=100;
    p->y-=53;
    return 1;
}
int GetClientRect(intptr_t hwnd, int *rect) {
    rect[0]=rect[1]=0;
    rect[2]=wx_scenario==2 ? 220 : 280;
    rect[3]=380;
    return hwnd==999;
}
intptr_t ChildWindowFromPointEx(intptr_t hwnd, pixel p, uint32_t flags) {
    return wx_scenario==3 || flags!=0 ? 888 : hwnd;
}
int16_t GetAsyncKeyState(int key) { return wx_scenario==4 && key==1 ? -32768 : 0; }
struct gui_state { int size,flags; intptr_t active,focus,capture,menu,move,caret; int rect[4]; };
int GetGUIThreadInfo(uint32_t thread, struct gui_state *info) {
    if (thread!=0 || info->size!=sizeof(*info) || wx_scenario==8) return 0;
    info->active=321;
    if (wx_scenario==9) info->capture=123;
    if (wx_scenario==10) info->flags=4;
    return 1;
}
intptr_t WeixinMessage(uint32_t msg, intptr_t w, intptr_t l, uint32_t flags, uint32_t timeout) {
    int down=wx_count++==0;
    int x=wx_scenario==7 ? 22 : 214;
    if (wx_count>2 || msg!=(down ? 0x201 : 0x202) || w!=down || l!=(x|(21<<16)) ||
        flags!=0x23 || timeout!=800) wx_malformed=1;
    return !wx_malformed && wx_scenario!=(down ? 5 : 6);
}
