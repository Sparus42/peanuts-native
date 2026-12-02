// Gamepads, keyboard and rumble on the Linux host (NXHOST_SDL), through SDL3. SDL's events become the calls the Android launcher makes into input_android.c (input_android.h), so
// both hosts share one input path: players and their slots (pad_slots.h), the game's swaps and disconnects, the controller applet's join screen, DM_PAD_MAP, the stick dead zone,
// a controller's own gyroscope (pad_motion.h) and rumble. The front end (front_linux.c) calls front_linux_input_start on the main thread once SDL is up, and hands every event it
// pumps to front_linux_on_sdl_event.
//
// Face buttons go by the letters printed on them: a pad whose letters SDL knows (Xbox-style, as the Thor's controls through Steam Input, or Nintendo-style) presses the Switch
// button of the same letter, so the Thor's bottom button, A, is the Switch's A (labelled 1: Android's BUTTON_A / B / X / Y as letters). By position the Thor's buttons came out
// flipped (Kevin, 2026-12-01). A pad without letters (PlayStation symbols) goes by position, as a Switch places them (labelled 0: SOUTH is B). Steam Input stays the place to
// remap; DM_PAD_BY_POSITION=1 maps every pad by position instead. Sticks are -32768..32767 with y down, as Android's -1..1; triggers 0..32767.
// SDL's gamepad sensors: accelerometer in m/s² (specific force, +9.81 up at rest), gyroscope in rad/s, x to the pad's right, y up out of its face, z toward the player. Android's
// controller frame (pad_motion.h) is x right, y toward the pad's top edge, z out of the face: (x, -z, y) of SDL's, a rotation, the same for both sensors.
// On ArmadaOS the AYN Thor's built-in controls come through InputPlumber as a virtual Steam gamepad (28de:11ff), which SDL hides unless asked: SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD
// is set to 1 here, in the environment, because SDL reads it from there and not from its hints (a value already set wins).
// The Thor's gyroscope: InputPlumber reads the IMU (ADSP, through FastRPC) and puts it, mount matrix and calibration applied, into a Steam Deck–format HID device of its own
// (uhid, 28de:12f0 "Generic Steam Controller", a hidraw node the user may read) for Steam Input; Steam's virtual pad carries no motion. deck_imu_thread reads that hidraw
// alongside Steam (hidraw gives each reader every report) and feeds its accelerometer and gyroscope to the built-in pad's player (the first Valve pad: 28de:11ff from InputPlumber, or Steam Input's own pad when Steam starts the game). Deck report 0x09:
// int16 accelerometer x, y, z at bytes 24, 26, 28 (16384 = 1 G) and gyroscope at 30, 32, 34 (32768 = 2000 °/s), in the frame Android's controllers use (x right, y to the top
// edge, z out of the face), so they go to nxhost_input_motion as they are. DM_DECK_IMU=0 leaves it off; DM_DECK_IMU=<path> names the hidraw node.
// The keyboard is one more pad (KEYBOARD_DEVICE): arrows for the D-pad, X / Z / S / A for A / B / X / Y as a Switch places them, Q / W for L / R, 1 / 2 for ZL / ZR, Enter for
// Plus, Backspace for Minus; DM_KEYBOARD=0 leaves it out.
#include "../dm.h"
#include "../hle.h"
#include "../android/input_android.h"
#include <SDL3/SDL.h>
#include <math.h>
#include <pthread.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "sdl_hooks.h"   // front_linux_input_start, front_linux_on_sdl_event: the strong definitions of the front end's weak hooks

#define MAXPADS 16
#define KEYBOARD_DEVICE 0x7ffffff0   // the keyboard's device number (SDL's joystick IDs count up from 1)
static pthread_mutex_t g_mu = PTHREAD_MUTEX_INITIALIZER;   // g_pads: the event thread changes it, the rumble thread reads it
static struct { SDL_JoystickID id; SDL_Gamepad *g; float acc[3]; int have_acc, rumble, letters; } g_pads[MAXPADS];
static int g_started, g_keyboard = -1;
static _Atomic int g_builtin = -1;   // the SDL id of the handheld's own controls (the first Valve pad: InputPlumber's 28de:11ff, or Steam Input's 28de:12f0 under Steam), whose player the Deck-format IMU drives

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
// A face button by the letter printed on it (SDL's label), for a pad that goes by letters; -1 for any other button
static int letter_key(SDL_Gamepad *g, SDL_GamepadButton b) {
    if (b != SDL_GAMEPAD_BUTTON_SOUTH && b != SDL_GAMEPAD_BUTTON_EAST && b != SDL_GAMEPAD_BUTTON_WEST && b != SDL_GAMEPAD_BUTTON_NORTH) return -1;
    switch (SDL_GetGamepadButtonLabel(g, b)) {
    case SDL_GAMEPAD_BUTTON_LABEL_A: return AK_BUTTON_A;
    case SDL_GAMEPAD_BUTTON_LABEL_B: return AK_BUTTON_B;
    case SDL_GAMEPAD_BUTTON_LABEL_X: return AK_BUTTON_X;
    case SDL_GAMEPAD_BUTTON_LABEL_Y: return AK_BUTTON_Y;
    default: return -1;
    }
}
static int has_letters(SDL_Gamepad *g) {
    const char *e = getenv("DM_PAD_BY_POSITION"); if (e && atoi(e)) return 0;
    return letter_key(g, SDL_GAMEPAD_BUTTON_SOUTH) >= 0 && letter_key(g, SDL_GAMEPAD_BUTTON_EAST) >= 0 && letter_key(g, SDL_GAMEPAD_BUTTON_WEST) >= 0 && letter_key(g, SDL_GAMEPAD_BUTTON_NORTH) >= 0;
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
    int letters = has_letters(g);
    if (k >= 0) { g_pads[k].id = id; g_pads[k].g = g; g_pads[k].have_acc = 0; g_pads[k].rumble = rumble_cap; g_pads[k].letters = letters; }
    pthread_mutex_unlock(&g_mu);
    if (k < 0) { LOG("[RED] input: more than %d gamepads: %s left out", MAXPADS, name); SDL_CloseGamepad(g); return; }
    int p = nxhost_input_device_added((int)id, name, letters);
    int expected = -1;
    // The handheld's controls are Valve's: InputPlumber's pad (28de:11ff) outside Steam, Steam Input's own pad (under Game Mode
    // 28de:12f0 "SteamOS Handheld Controller") when Steam starts the game
    if (SDL_GetGamepadVendor(g) == 0x28de) atomic_compare_exchange_strong(&g_builtin, &expected, (int)id);
    LOG("input: SDL gamepad %u: %s (%04x:%04x, %s), face buttons by %s%s%s%s, player %d", (unsigned)id, name, SDL_GetGamepadVendor(g), SDL_GetGamepadProduct(g),
        SDL_GetGamepadPath(g) ? SDL_GetGamepadPath(g) : "no path", letters ? "their letters" : "position", rumble_cap ? ", rumble" : "", motion ? ", gyroscope and accelerometer" : "",
        atomic_load(&g_builtin) == (int)id ? ", the handheld's IMU" : "", p + 1);
}
static void pad_removed(SDL_JoystickID id) {
    pthread_mutex_lock(&g_mu);
    int k = pad_index(id); SDL_Gamepad *g = k >= 0 ? g_pads[k].g : NULL;
    if (k >= 0) g_pads[k].g = NULL;
    int was = (int)id; atomic_compare_exchange_strong(&g_builtin, &was, -1);
    pthread_mutex_unlock(&g_mu);
    if (!g) return;
    nxhost_input_device_removed((int)id);
    SDL_CloseGamepad(g);
}

// ---- The handheld's IMU from InputPlumber's Steam Deck–format hidraw (see the top) ----
static int deck_hidraw(char *path, size_t n) {   // the first hidraw whose HID_ID is Valve's 12f0 (InputPlumber's) or 1205 (a Deck's own)
    DIR *d = opendir("/sys/class/hidraw"); if (!d) return 0;
    int found = 0;
    for (struct dirent *e; !found && (e = readdir(d));) {
        if (strncmp(e->d_name, "hidraw", 6)) continue;
        char u[300], line[256]; snprintf(u, sizeof u, "/sys/class/hidraw/%s/device/uevent", e->d_name);
        FILE *f = fopen(u, "r"); if (!f) continue;
        while (fgets(line, sizeof line, f))
            if (!strncmp(line, "HID_ID=", 7) && (strcasestr(line, ":000028DE:000012F0") || strcasestr(line, ":000028DE:00001205"))) { found = 1; snprintf(path, n, "/dev/%s", e->d_name); }
        fclose(f);
    }
    closedir(d);
    return found;
}
// The handheld held as a handheld, shown to a game as a controller held flat. In console mode player 1 is a full-key (Pro) controller, and games read a Pro Controller as held
// level: left / right is a turn about its own z. The Thor is held upright like a handheld, so a left / right turn is mostly about its y and a game saw about half of it. The
// frame is turned about x by the tilt of the measured gravity (smoothed over LEVEL_TAU_S), so the controller the game sees always lies flat: a turn about x (up / down) is the
// same, and the turn about the world's vertical lands on z. Not in handheld mode, where the Thor is the console and its own frame is the console's; not with DM_MOTION_AXES
// (the axes set by hand); DM_MOTION_LEVEL=0 leaves it off
#define LEVEL_TAU_S 1.5f
typedef struct { float y, z; int on; } level_state;
static void level_apply(level_state *l, float acc[3], float gyro[3], float dt) {
    if (!l->on) { l->y = acc[1]; l->z = acc[2]; l->on = 1; }
    else { float k = dt > 0 ? fminf(1.f, dt / LEVEL_TAU_S) : 0; l->y += k * (acc[1] - l->y); l->z += k * (acc[2] - l->z); }
    float n = sqrtf(l->y * l->y + l->z * l->z); if (n < 1.f) return;   // gravity along x (on its side): no tilt to take off
    float c = l->z / n, s = l->y / n;   // the rotation about x that takes the smoothed up direction (0, y, z) to (0, 0, n)
    float ay = acc[1] * c - acc[2] * s, az = acc[1] * s + acc[2] * c; acc[1] = ay; acc[2] = az;
    float gy = gyro[1] * c - gyro[2] * s, gz = gyro[1] * s + gyro[2] * c; gyro[1] = gy; gyro[2] = gz;
}
static int level_wanted(void) {
    const char *e = getenv("DM_MOTION_LEVEL"); if (e && !atoi(e)) return 0;
    e = getenv("DM_MOTION_AXES"); if (e && *e) return 0;
    return dm_opmode() != 0;
}

static void *deck_imu_thread(void *arg) {
    (void)arg; plat_thread_set_name("dm deck imu");
    const char *e = getenv("DM_DECK_IMU"); char path[64]; int logged_none = 0;
    for (;;) {
        int have = e && *e == '/' ? (snprintf(path, sizeof path, "%s", e), 1) : deck_hidraw(path, sizeof path);
        int fd = have ? open(path, O_RDONLY | O_CLOEXEC) : -1;
        if (fd < 0) {
            if (!logged_none++) LOG("input: no Steam Deck–format IMU (%s%s): the handheld's gyroscope is not read", have ? path : "no Valve hidraw", have ? strerror(errno) : "");
            sleep(2); continue;
        }
        LOG("input: the handheld's gyroscope and accelerometer from %s (InputPlumber's Steam Deck–format device)", path); logged_none = 0;
        uint8_t r[64]; ssize_t n; int first = 0; level_state lv = {0}; uint64_t last_ns = 0; int lv_mode = -1;
        while ((n = read(fd, r, sizeof r)) > 0) {
            if (n < 36 || r[0] != 1 || r[2] != 9) continue;   // the Deck state report only
            int dev = atomic_load(&g_builtin); if (dev < 0) continue;
            float acc[3], gyro[3];
            for (int i = 0; i < 3; i++) {
                int16_t a = (int16_t)(r[24 + 2 * i] | r[25 + 2 * i] << 8), w = (int16_t)(r[30 + 2 * i] | r[31 + 2 * i] << 8);
                acc[i] = a / 16384.f * 9.80665f; gyro[i] = w / 32768.f * 2000.f * 3.14159265f / 180.f;
            }
            struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); uint64_t now = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
            int lw = level_wanted();   // the mode can change while the game runs (the in-game panel's Console mode)
            if (lw != lv_mode) { lv_mode = lw; lv.on = 0; LOG("input: the handheld's IMU %s", lw ? "as a controller held flat (console mode: its tilt taken off)" : "in its own frame"); }
            if (lw) level_apply(&lv, acc, gyro, last_ns ? (float)((double)(now - last_ns) / 1e9) : 0);
            last_ns = now;
            if (!first++) LOG("input: the handheld's IMU drives SDL gamepad %d (player %d)", dev, nxhost_input_device_player(dev) + 1);
            if (!nxhost_input_motion(dev, acc, gyro)) { close(fd); LOG("input: motion is off (DM_MOTION=0): the handheld's IMU is not read"); return NULL; }
        }
        close(fd);
        LOG("[RED] input: %s stopped (%s): looking for it again", path, n < 0 ? strerror(errno) : "end of file");
        sleep(2);
    }
    return NULL;
}
static void deck_imu_start(void) {
    const char *e = getenv("DM_DECK_IMU"); if (e && !strcmp(e, "0")) return;
    pthread_t t; if (!pthread_create(&t, NULL, deck_imu_thread, NULL)) pthread_detach(t);
}

void front_linux_input_start(void) {
    if (g_started) return;
    g_started = 1;
    // Before the subsystem starts: the Thor's controls are a virtual Steam gamepad (see the top), and the window may not have focus under gamescope
    setenv("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", "1", 0);   // read from the environment (a hint set with SDL_SetHint is not seen), on the main thread before SDL's threads
    SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
    if (!SDL_InitSubSystem(SDL_INIT_GAMEPAD)) { LOG("[RED] input: SDL cannot start its gamepads (%s): no controller input", SDL_GetError()); return; }
    const char *e = getenv("DM_KEYBOARD"); g_keyboard = !e || atoi(e) != 0;
    // Every player may have a vibrator: rumble() finds the pad that holds the player when the game asks, so a pad that moves to another player keeps its rumble
    nxhost_rumble_callback(rumble, NULL);
    for (int p = 0; p < DM_PLAYERS; p++) nxhost_rumble_route(p, true);
    LOG("input: SDL gamepads on (SDL %d.%d.%d); keyboard as a pad %s", SDL_VERSIONNUM_MAJOR(SDL_GetVersion()), SDL_VERSIONNUM_MINOR(SDL_GetVersion()),
        SDL_VERSIONNUM_MICRO(SDL_GetVersion()), g_keyboard ? "on (arrows, X Z S A, Q W, 1 2, Enter, Backspace)" : "off (DM_KEYBOARD=0)");
    deck_imu_start();
    // SDL queues a GAMEPAD_ADDED for each pad already connected: the pump opens them
}

// The game window's touchscreen (front.h dm_touch_set: the whole set of points, normalized to the window, which shows the game's picture): SDL's finger events
// (gamescope hands a touchscreen to the focused game as touches), and a left mouse button held as one more touch (gamescope's touch-as-mouse modes, a desktop's
// mouse); the mouse SDL makes from touches itself is left out. DM_TOUCH=0 turns both off
#include "../front.h"
enum { TOUCH_MAX = 10 };
static struct { SDL_FingerID id; int used; float x, y; } g_fing[TOUCH_MAX];
static int g_mouse_down; static float g_mouse_x, g_mouse_y;
static void touch_push(void) {
    dm_touch t[TOUCH_MAX + 1]; int n = 0;
    for (int i = 0; i < TOUCH_MAX; i++) if (g_fing[i].used) t[n++] = (dm_touch){(uint32_t)i, g_fing[i].x, g_fing[i].y};
    if (g_mouse_down) t[n++] = (dm_touch){TOUCH_MAX, g_mouse_x, g_mouse_y};
    dm_touch_set(t, n);
}
static float clamp01(float v) { return v < 0.f ? 0.f : v > 0.9999f ? 0.9999f : v; }
static int touch_event(const SDL_Event *e) {
    static int on = -1; if (on < 0) { const char *v = getenv("DM_TOUCH"); on = !v || !*v || atoi(v) != 0; }
    switch (e->type) {
    case SDL_EVENT_FINGER_DOWN: case SDL_EVENT_FINGER_MOTION: case SDL_EVENT_FINGER_UP: case SDL_EVENT_FINGER_CANCELED: {
        if (!on) return 1;
        int k = -1, fr = -1;
        for (int i = 0; i < TOUCH_MAX; i++) { if (g_fing[i].used && g_fing[i].id == e->tfinger.fingerID) k = i; if (!g_fing[i].used && fr < 0) fr = i; }
        if (e->type == SDL_EVENT_FINGER_DOWN && k < 0) k = fr;
        if (k < 0) return 1;
        if (e->type == SDL_EVENT_FINGER_UP || e->type == SDL_EVENT_FINGER_CANCELED) g_fing[k].used = 0;
        else { g_fing[k].used = 1; g_fing[k].id = e->tfinger.fingerID; g_fing[k].x = clamp01(e->tfinger.x); g_fing[k].y = clamp01(e->tfinger.y); }
        static int said; if (!said++) LOG("input: touchscreen on the game window (SDL touches; DM_TOUCH=0 turns it off)");
        touch_push();
        return 1; }
    case SDL_EVENT_MOUSE_BUTTON_DOWN: case SDL_EVENT_MOUSE_BUTTON_UP: case SDL_EVENT_MOUSE_MOTION: {
        SDL_MouseID which = e->type == SDL_EVENT_MOUSE_MOTION ? e->motion.which : e->button.which;
        if (!on || which == SDL_TOUCH_MOUSEID) return 1;
        if (e->type != SDL_EVENT_MOUSE_MOTION && e->button.button != SDL_BUTTON_LEFT) return 1;
        if (e->type == SDL_EVENT_MOUSE_MOTION && !g_mouse_down) return 1;
        SDL_Window *w = SDL_GetWindowFromID(e->type == SDL_EVENT_MOUSE_MOTION ? e->motion.windowID : e->button.windowID);
        int ww = 0, wh = 0; if (!w || !SDL_GetWindowSize(w, &ww, &wh) || ww <= 0 || wh <= 0) return 1;
        float x = e->type == SDL_EVENT_MOUSE_MOTION ? e->motion.x : e->button.x, y = e->type == SDL_EVENT_MOUSE_MOTION ? e->motion.y : e->button.y;
        g_mouse_x = clamp01(x / (float)ww); g_mouse_y = clamp01(y / (float)wh);
        if (e->type == SDL_EVENT_MOUSE_BUTTON_DOWN) g_mouse_down = 1; else if (e->type == SDL_EVENT_MOUSE_BUTTON_UP) g_mouse_down = 0;
        static int said; if (!said++) LOG("input: the left mouse button touches the game window (gamescope's touch as mouse, or a desktop's mouse)");
        touch_push();
        return 1; }
    default: return 0;
    }
}

void front_linux_on_sdl_event(const SDL_Event *e) {
    if (!g_started) return;
    if (touch_event(e)) return;
    switch (e->type) {
    case SDL_EVENT_GAMEPAD_ADDED: pad_added(e->gdevice.which); break;
    case SDL_EVENT_GAMEPAD_REMOVED: pad_removed(e->gdevice.which); break;
    case SDL_EVENT_GAMEPAD_BUTTON_DOWN: case SDL_EVENT_GAMEPAD_BUTTON_UP: {
        int i = pad_index(e->gbutton.which);   // g_pads changes on this thread only
        int k = i >= 0 && g_pads[i].letters ? letter_key(g_pads[i].g, (SDL_GamepadButton)e->gbutton.button) : -1;
        if (k < 0) k = android_key((SDL_GamepadButton)e->gbutton.button);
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
