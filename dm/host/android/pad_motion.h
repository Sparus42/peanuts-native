// A controller's own motion sensors (Android InputDevice.getSensorManager: a DualSense's gyroscope and accelerometer) on their way to the host's six-axis sensor.
// Pure C, no host state, so a host build checks it without a phone (tests/t_pad_motion.c).
// In: acceleration in m/s² as the specific force (+9.81 on the axis pointing up at rest, Android's convention) and rotation rate in rad/s, in the controller's own frame.
// Out: acceleration in G as gravity's direction ((0, 0, -1) when the controller lies flat and face up, what dm_motion_set takes) and the rotation rate with its rest offset taken off.
// The rest offset: a gyroscope reads a small constant rate while still (the kernel driver applies the factory calibration; what is left drifts with temperature). While the controller
// is still (rate under STILL_W after the offset, |acceleration| within STILL_G of 1 G) for HOLD_NS, the mean rate over that time becomes the new offset (half way on the next ones),
// so a controller that rests on a table stays calm and one in the hand is not trimmed. A hand's tremor stays over STILL_W, and any sample over it restarts the wait.
// The accelerometer's own 1 G: some sensors read gravity off scale (the AYN Thor's, through InputPlumber, reads about 1.14 G at rest), which kept the rest test above from ever
// passing and the host's tilt correction (motion_fusion.h, trusts only |acc| near 1 G) from ever acting, so the orientation drifted and turns were read around the wrong axis.
// Whenever |acc| holds steady (spread under SCALE_SD) for HOLD_NS while the controller turns slower than SCALE_W (a hand holding it still enough: no linear acceleration to
// speak of), its mean is what this sensor reads for 1 G; the output is divided by it (the first one taken as it is, later ones blended in by SCALE_BLEND).
#pragma once
#include <math.h>
#include <stdint.h>

#define PAD_MOTION_STILL_W 0.06f     // rad/s (3.4 degrees a second)
#define PAD_MOTION_STILL_G 0.06f     // G
#define PAD_MOTION_HOLD_NS 400000000ull
#define PAD_MOTION_MIN_N 20          // samples in a window (the sensors run at 200 Hz or so)
#define PAD_MOTION_GAP_NS 100000000ull   // a gap between samples this long restarts the window
#define PAD_MOTION_SCALE_W 0.35f     // rad/s (20 degrees a second): slower than this the accelerometer measures gravity alone
#define PAD_MOTION_SCALE_SD 0.015f   // G: the spread of |acc| over the window
#define PAD_MOTION_SCALE_MIN 0.7f    // G: a sensor's 1 G outside this range is a fault, not a scale
#define PAD_MOTION_SCALE_MAX 1.4f
#define PAD_MOTION_SCALE_BLEND 0.2f

typedef struct {
    float bias[3]; double sum[3]; int n, have_bias; uint64_t t0, last;
    float scale; double s_sum, s_sum2; int s_n; uint64_t s_t0;   // the sensor's 1 G (0 until found) and its window
} pad_motion_cal;

static inline void pad_motion_cal_reset(pad_motion_cal *c) { *c = (pad_motion_cal){{0}}; }

// One sample: fills acc_g and w (rad/s, offset taken off). t_ns: any steady clock
static inline void pad_motion_feed(pad_motion_cal *c, const float acc_ms2[3], const float gyro[3], uint64_t t_ns, float acc_g[3], float w[3]) {
    for (int i = 0; i < 3; i++) { acc_g[i] = -acc_ms2[i] / 9.80665f; w[i] = gyro[i] - c->bias[i]; }
    float n = sqrtf(acc_g[0] * acc_g[0] + acc_g[1] * acc_g[1] + acc_g[2] * acc_g[2]);
    float r = sqrtf(w[0] * w[0] + w[1] * w[1] + w[2] * w[2]);
    int gap = c->last && t_ns - c->last > PAD_MOTION_GAP_NS;
    // the sensor's 1 G (see the top)
    if (!(isfinite(r) && isfinite(n) && r < PAD_MOTION_SCALE_W && n > PAD_MOTION_SCALE_MIN && n < PAD_MOTION_SCALE_MAX) || gap) c->s_n = 0;
    else {
        if (!c->s_n) { c->s_t0 = t_ns; c->s_sum = c->s_sum2 = 0; }
        c->s_sum += n; c->s_sum2 += (double)n * n; c->s_n++;
        if (c->s_n >= PAD_MOTION_MIN_N && t_ns - c->s_t0 >= PAD_MOTION_HOLD_NS) {
            double m = c->s_sum / c->s_n, v = c->s_sum2 / c->s_n - m * m;
            if (v < (double)PAD_MOTION_SCALE_SD * PAD_MOTION_SCALE_SD) c->scale = c->scale > 0 ? c->scale + PAD_MOTION_SCALE_BLEND * ((float)m - c->scale) : (float)m;
            c->s_n = 0;
        }
    }
    if (c->scale > 0) { for (int i = 0; i < 3; i++) acc_g[i] /= c->scale; n /= c->scale; }
    int still = isfinite(r) && isfinite(n) && r < PAD_MOTION_STILL_W && fabsf(n - 1.f) < PAD_MOTION_STILL_G;
    if (!still || gap) { c->n = 0; c->sum[0] = c->sum[1] = c->sum[2] = 0; }
    c->last = t_ns;
    if (!still) return;
    if (!c->n) c->t0 = t_ns;
    for (int i = 0; i < 3; i++) c->sum[i] += gyro[i];   // the raw rate: the offset is the mean of what the sensor says at rest
    c->n++;
    if (c->n >= PAD_MOTION_MIN_N && t_ns - c->t0 >= PAD_MOTION_HOLD_NS) {
        for (int i = 0; i < 3; i++) {
            float m = (float)(c->sum[i] / c->n);
            c->bias[i] = c->have_bias ? c->bias[i] + 0.5f * (m - c->bias[i]) : m;
        }
        c->have_bias = 1; c->n = 0; c->sum[0] = c->sum[1] = c->sum[2] = 0;
        for (int i = 0; i < 3; i++) w[i] = gyro[i] - c->bias[i];   // this sample too
    }
}
