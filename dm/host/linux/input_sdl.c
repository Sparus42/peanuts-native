// Gamepads, keyboard and rumble on the Linux host (NXHOST_SDL), through SDL3. SDL's events become the calls the Android launcher makes into input_android.c (input_android.h), so
// both hosts share one input path: players and their slots (pad_slots.h), the game's swaps and disconnects, the controller applet's join screen, DM_PAD_MAP, the stick dead zone,
// a controller's own gyroscope (pad_motion.h) and rumble. The front end (front_linux.c) calls front_linux_input_start on the main thread once SDL is up, and hands every event it
// pumps to front_linux_on_sdl_event.
//
// SDL3 names gamepad buttons by position (SOUTH, EAST, WEST, NORTH), which is what Android's BUTTON_A / B / X / Y mean, so a pad goes in by position (labelled 0) and the
// Switch's A is the right face button whatever the pad prints on it, as pad_apple.h does. Sticks are -32768..32767 with y down, as Android's -1..1; triggers 0..32767.
// SDL's gamepad sensors: accelerometer in m/s² (specific force, +9.81 up at rest), gyroscope in rad/s, x to the pad's right, y up out of its face, z toward the player. Android's
// controller frame (pad_motion.h) is x right, y toward the pad's top edge, z out of the face: (x, -z, y) of SDL's, a rotation, the same for both sensors.
// On ArmadaOS the AYN Thor's built-in controls come through InputPlumber as a virtual Steam gamepad (28de:11ff), which SDL hides unless asked: SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD
// is set to 1 here (the environment still wins). The Thor exposes no gyroscope to Linux, so only an external controller with sensors (DualSense, Switch Pro) gives motion.
// The keyboard is one more pad (KEYBOARD_DEVICE): arrows for the D-pad, X / Z / S / A for A / B / X / Y as a Switch places them, Q / W for L / R, 1 / 2 for ZL / ZR, Enter for
// Plus, Backspace for Minus; DM_KEYBOARD=0 leaves it out.
#include "../dm.h"
#include "../android/input_android.h"
#include <SDL3/SDL.h>
#include <math.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

void front_linux_input_start(void);
void front_linux_on_sdl_event(const SDL_Event *e);

#define MAXPADS 16
#define KEYBOARD_DEVICE 0x7ffffff0   // the keyboard's device number (SDL's joystick IDs count up from 1)
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;   // g_pads: the event thread changes it, the rumble thread reads it
static struct { SDL_JoystickID id; SDL_Gamepad *g; float acc[3]; int have_acc, rumble; } g_pads[MAXPADS];
static int g_started, g_keyboard = -1;

static int pad_index(SDL_JoystickID id) { for (int i = 0; i < MAXPADS; i++) if (g_pads[i].g && g_pads[i].id == id) return i; return -1; }

static int android_key(SDL_GamepadButton b) {
    switch (b) {
    case SDL_GAMEPAD_BUTTON_SOUTH: return AK_BUTTON_A;
    case SDL_GAMEPAD_BUTTON_EAST: return AK_BUTTON_B;
    case SDL_GAMEPAD_BUTTON_WEST: return AK_BUTTON_X;
    case SDL_GAMEPAD_BUTTON_NORTH: return AK_BUTTON_Y;
    case SDL_GAMEPAD_BUTTON_LEFT_SHOULDER: return AK_BUTTON_L1;
    case SDL_GAMEPAD_BUTTON_RIGHT_SHOULDER: return AK_BUTTON_R1;
    case SDL_GAMEPAD_BUTTON_LEFT_STICK: return AK_BUTTON_THUMBL;
    case SDL_GAMEPAD_BUTTON_RIGHT_STICK: return AK_BUTTON_THUMBR;
    case SDL_GAMEPAD_BUTTON_START: return AK_BUTTON_START;
    case SDL_GAMEPAD_BUTTON_BACK: return AK_BUTTON_SELECT;
    case SDL_GAMEPAD_BUTTON_GUIDE: return AK_BUTTON_MODE;
    case SDL_GAMEPAD_BUTTON_DPAD_UP: return AK_DPAD_UP;
    case SDL_GAMEPAD_BUTTON_DPAD_DOWN: return AK_DPAD_DOWN;
    case SDL_GAMEPAD_BUTTON_DPAD_LEFT: return AK_DPAD_LEFT;
    case SDL_GAMEPAD_BUTTON_DPAD_RIGHT: return AK_DPAD_RIGHT;
    default: return -1;   // paddles, the touchpad click, Misc (Share / Capture): not a Switch button
    }
}
static int android_axis(SDL_GamepadAxis a, int16_t v, float *out) {
    float f = v < 0 ? v / 32768.f : v / 32767.f;
    switch (a) {
    case SDL_GAMEPAD_AXIS_LEFTX: *out = f; return AA_X;
    case SDL_GAMEPAD_AXIS_LEFTY: *out = f; return AA_Y;
    case SDL_GAMEPAD_AXIS_RIGHTX: *out = f; return AA_Z;
    case SDL_GAMEPAD_AXIS_RIGHTY: *out = f; return AA_RZ;
    case SDL_GAMEPAD_AXIS_LEFT_TRIGGER: *out = f < 0 ? 0 : f; return AA_LTRIGGER;
    case SDL_GAMEPAD_AXIS_RIGHT_TRIGGER: *out = f < 0 ? 0 : f; return AA_RTRIGGER;
    default: return -1;
    }
}
static int keyboard_key(SDL_Keycode k) {
    switch (k) {
    case SDLK_UP: return AK_DPAD_UP;
    case SDLK_DOWN: return AK_DPAD_DOWN;
    case SDLK_LEFT: return AK_DPAD_LEFT;
    case SDLK_RIGHT: return AK_DPAD_RIGHT;
    case SDLK_X: return AK_BUTTON_B;   // east: the Switch's A
    case SDLK_Z: return AK_BUTTON_A;   // south: B
    case SDLK_S: return AK_BUTTON_Y;   // north: X
    case SDLK_A: return AK_BUTTON_X;   // west: Y
    case SDLK_Q: return AK_BUTTON_L1;
    case SDLK_W: return AK_BUTTON_R1;
    case SDLK_1: return AK_BUTTON_L2;
    case SDLK_2: return AK_BUTTON_R2;
    case SDLK_RETURN: return AK_BUTTON_START;
    case SDLK_BACKSPACE: return AK_BUTTON_SELECT;
    default: return -1;
    }
}

// Rumble: the host's rumble thread calls this for each player whose vibration changes (input_android.c). intensity 0..1, sharpness 0..1 (low to high frequency) shares the
// strength between the low- and high-frequency motors: 0.5 drives both alike
static void rumble(void *ctx, int player, float intensity, float sharpness) {
    (void)ctx;
    float lo = intensity * fminf(1.f, 2.f * (1.f - sharpness)), hi = intensity * fminf(1.f, 2.f * sharpness);
    pthread_mutex_lock(&g_mu);
    for (int i = 0; i < MAXPADS; i++)
        if (g_pads[i].g && g_pads[i].rumble && nxhost_input_device_player((int)g_pads[i].id) == player)
            SDL_RumbleGamepad(g_pads[i].g, (Uint16)(lo * 65535.f), (Uint16)(hi * 65535.f), intensity > 0 ? 60000 : 0);
    pthread_mutex_unlock(&g_mu);
}

static void pad_added(SDL_JoystickID id) {
    if (pad_index(id) >= 0) return;
    SDL_Gamepad *g = SDL_OpenGamepad(id);
    if (!g) { LOG("[RED] input: SDL cannot open gamepad %u (%s)", (unsigned)id, SDL_GetError()); return; }
    const char *name = SDL_GetGamepadName(g); if (!name) name = "gamepad";
    SDL_PropertiesID props = SDL_GetGamepadProperties(g);
    int rumble_cap = props && SDL_GetBooleanProperty(props, SDL_PROP_GAMEPAD_CAP_RUMBLE_BOOLEAN, false);
    int motion = SDL_GamepadHasSensor(g, SDL_SENSOR_ACCEL) && SDL_GamepadHasSensor(g, SDL_SENSOR_GYRO);
    if (motion) motion = SDL_SetGamepadSensorEnabled(g, SDL_SENSOR_ACCEL, true) && SDL_SetGamepadSensorEnabled(g, SDL_SENSOR_GYRO, true);
    pthread_mutex_lock(&g_mu);
    int k = -1; for (int i = 0; i < MAXPADS && k < 0; i++) if (!g_pads[i].g) k = i;
    if (k >= 0) { g_pads[k].id = id; g_pads[k].g = g; g_pads[k].have_acc = 0; g_pads[k].rumble = rumble_cap; }
    pthread_mutex_unlock(&g_mu);
    if (k < 0) { LOG("[RED] input: more than %d gamepads: %s left out", MAXPADS, name); SDL_CloseGamepad(g); return; }
    int p = nxhost_input_device_added((int)id, name, 0);
    LOG("input: SDL gamepad %u: %s (%04x:%04x, %s)%s%s, player %d", (unsigned)id, name, SDL_GetGamepadVendor(g), SDL_GetGamepadProduct(g),
        SDL_GetGamepadPath(g) ? SDL_GetGamepadPath(g) : "no path", rumble_cap ? ", rumble" : "", motion ? ", gyroscope and accelerometer" : "", p + 1);
}
static void pad_removed(SDL_JoystickID id) {
    pthread_mutex_lock(&g_mu);
    int k = pad_index(id); SDL_Gamepad *g = k >= 0 ? g_pads[k].g : NULL;
    if (k >= 0) g_pads[k].g = NULL;
    pthread_mutex_unlock(&g_mu);
    if (!g) return;
    nxhost_input_device_removed((int)id);
    SDL_CloseGamepad(g);
}

void front_linux_input_start(void) {
    if (g_started) return;
    g_started = 1;
    // Before the subsystem starts: the Thor's controls are a virtual Steam gamepad (see the top), and the window may not have focus under gamescope
    SDL_SetHint("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", "1");
    SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
    if (!SDL_InitSubSystem(SDL_INIT_GAMEPAD)) { LOG("[RED] input: SDL cannot start its gamepads (%s): no controller input", SDL_GetError()); return; }
    const char *e = getenv("DM_KEYBOARD"); g_keyboard = !e || atoi(e) != 0;
    // Every player may have a vibrator: rumble() finds the pad that holds the player when the game asks, so a pad that moves to another player keeps its rumble
    nxhost_rumble_callback(rumble, NULL);
    for (int p = 0; p < DM_PLAYERS; p++) nxhost_rumble_route(p, true);
    LOG("input: SDL gamepads on (SDL %d.%d.%d); keyboard as a pad %s", SDL_VERSIONNUM_MAJOR(SDL_GetVersion()), SDL_VERSIONNUM_MINOR(SDL_GetVersion()),
        SDL_VERSIONNUM_MICRO(SDL_GetVersion()), g_keyboard ? "on (arrows, X Z S A, Q W, 1 2, Enter, Backspace)" : "off (DM_KEYBOARD=0)");
    // SDL queues a GAMEPAD_ADDED for each pad already connected: the pump opens them
}

void front_linux_on_sdl_event(const SDL_Event *e) {
    if (!g_started) return;
    switch (e->type) {
    case SDL_EVENT_GAMEPAD_ADDED: pad_added(e->gdevice.which); break;
    case SDL_EVENT_GAMEPAD_REMOVED: pad_removed(e->gdevice.which); break;
    case SDL_EVENT_GAMEPAD_BUTTON_DOWN: case SDL_EVENT_GAMEPAD_BUTTON_UP: {
        int k = android_key((SDL_GamepadButton)e->gbutton.button);
        if (k >= 0) nxhost_input_key((int)e->gbutton.which, k, e->gbutton.down);
        break; }
    case SDL_EVENT_GAMEPAD_AXIS_MOTION: {
        float v; int ax = android_axis((SDL_GamepadAxis)e->gaxis.axis, e->gaxis.value, &v);
        if (ax >= 0) nxhost_input_axis((int)e->gaxis.which, ax, v);
        break; }
    case SDL_EVENT_GAMEPAD_SENSOR_UPDATE: {
        const SDL_GamepadSensorEvent *s = &e->gsensor;
        int k = pad_index(s->which); if (k < 0) break;   // g_pads changes on this thread only: no lock to read it here
        float x = s->data[0], y = s->data[1], z = s->data[2], v[3] = {x, -z, y};   // SDL's frame to Android's (see the top)
        if (s->sensor == SDL_SENSOR_ACCEL) { memcpy(g_pads[k].acc, v, sizeof v); g_pads[k].have_acc = 1; }
        else if (s->sensor == SDL_SENSOR_GYRO && g_pads[k].have_acc && !nxhost_input_motion((int)s->which, g_pads[k].acc, v)) {
            SDL_SetGamepadSensorEnabled(g_pads[k].g, SDL_SENSOR_ACCEL, false); SDL_SetGamepadSensorEnabled(g_pads[k].g, SDL_SENSOR_GYRO, false);   // motion is off (DM_MOTION=0)
        }
        break; }
    case SDL_EVENT_KEY_DOWN: case SDL_EVENT_KEY_UP: {
        if (g_keyboard <= 0 || e->key.repeat) break;
        int k = keyboard_key(e->key.key);
        if (k >= 0) {
            static int named; if (!named) { named = 1; nxhost_input_device_added(KEYBOARD_DEVICE, "Keyboard", 0); }
            nxhost_input_key(KEYBOARD_DEVICE, k, e->key.down);
        }
        break; }
    case SDL_EVENT_WINDOW_FOCUS_LOST:   // nothing stays held while another window has the keyboard
        if (g_keyboard > 0 && nxhost_input_device_player(KEYBOARD_DEVICE) >= 0) {
            static const SDL_Keycode keys[] = {SDLK_UP, SDLK_DOWN, SDLK_LEFT, SDLK_RIGHT, SDLK_X, SDLK_Z, SDLK_S, SDLK_A, SDLK_Q, SDLK_W, SDLK_1, SDLK_2, SDLK_RETURN, SDLK_BACKSPACE};
            for (size_t i = 0; i < sizeof keys / sizeof *keys; i++) nxhost_input_key(KEYBOARD_DEVICE, keyboard_key(keys[i]), false);
        }
        break;
    default: break;
    }
}
