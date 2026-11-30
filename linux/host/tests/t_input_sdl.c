// nxhost_input_test: what SDL3 shows of the device's controllers, as input_sdl.c sets it up (the Steam virtual gamepad allowed, background events on), no game needed.
//   t_input_sdl [seconds]   lists each gamepad SDL opens (name, IDs, path, rumble, sensors) and prints its buttons and axes for that long (5 s by default), then a short rumble
#include <SDL3/SDL.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    int secs = argc > 1 ? atoi(argv[1]) : 5;
    SDL_SetHint("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", "1");
    SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
    if (!SDL_Init(SDL_INIT_GAMEPAD)) { printf("FAIL: SDL_Init: %s\n", SDL_GetError()); return 1; }
    int v = SDL_GetVersion(); printf("SDL %d.%d.%d\n", SDL_VERSIONNUM_MAJOR(v), SDL_VERSIONNUM_MINOR(v), SDL_VERSIONNUM_MICRO(v));
    int njoy = 0; SDL_JoystickID *j = SDL_GetJoysticks(&njoy);
    for (int i = 0; i < njoy; i++) printf("joystick %u: %s (%04x:%04x) gamepad=%d\n", (unsigned)j[i], SDL_GetJoystickNameForID(j[i]), SDL_GetJoystickVendorForID(j[i]), SDL_GetJoystickProductForID(j[i]), SDL_IsGamepad(j[i]));
    SDL_free(j);
    SDL_Gamepad *pads[16] = {0}; int npads = 0, events = 0;
    Uint64 end = SDL_GetTicks() + (Uint64)secs * 1000;
    while (SDL_GetTicks() < end) {
        SDL_Event e;
        if (!SDL_WaitEventTimeout(&e, 100)) continue;
        switch (e.type) {
        case SDL_EVENT_GAMEPAD_ADDED: {
            SDL_Gamepad *g = SDL_OpenGamepad(e.gdevice.which); if (!g) { printf("cannot open %u: %s\n", (unsigned)e.gdevice.which, SDL_GetError()); break; }
            if (npads < 16) pads[npads++] = g;
            SDL_PropertiesID p = SDL_GetGamepadProperties(g);
            printf("gamepad %u: %s (%04x:%04x) path %s, type %s, rumble %d, accel %d, gyro %d, south label %d\n", (unsigned)e.gdevice.which, SDL_GetGamepadName(g),
                   SDL_GetGamepadVendor(g), SDL_GetGamepadProduct(g), SDL_GetGamepadPath(g) ? SDL_GetGamepadPath(g) : "-", SDL_GetGamepadStringForType(SDL_GetGamepadType(g)),
                   SDL_GetBooleanProperty(p, SDL_PROP_GAMEPAD_CAP_RUMBLE_BOOLEAN, false), SDL_GamepadHasSensor(g, SDL_SENSOR_ACCEL), SDL_GamepadHasSensor(g, SDL_SENSOR_GYRO),
                   (int)SDL_GetGamepadButtonLabel(g, SDL_GAMEPAD_BUTTON_SOUTH));
            break; }
        case SDL_EVENT_GAMEPAD_BUTTON_DOWN: case SDL_EVENT_GAMEPAD_BUTTON_UP:
            if (events++ < 200) printf("pad %u button %s %s\n", (unsigned)e.gbutton.which, SDL_GetGamepadStringForButton(e.gbutton.button), e.gbutton.down ? "down" : "up");
            break;
        case SDL_EVENT_GAMEPAD_AXIS_MOTION:
            if (events++ < 200) printf("pad %u axis %s %d\n", (unsigned)e.gaxis.which, SDL_GetGamepadStringForAxis(e.gaxis.axis), e.gaxis.value);
            break;
        default: break;
        }
    }
    for (int i = 0; i < npads; i++) { int ok = SDL_RumbleGamepad(pads[i], 0x8000, 0x8000, 300); printf("rumble pad %d: %s\n", i, ok ? "sent" : SDL_GetError()); }
    SDL_Delay(400);
    printf("%d gamepad(s), %d input events\n", npads, events);
    SDL_Quit();
    return npads ? 0 : 1;
}
