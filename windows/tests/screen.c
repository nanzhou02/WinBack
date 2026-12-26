#include <stdint.h>
typedef struct {int x,y;} pixel;
int ClientToScreen(intptr_t hwnd,pixel *p) {if(hwnd!=999 || !p)return 0;p->x+=100;p->y+=53;return 1;}
