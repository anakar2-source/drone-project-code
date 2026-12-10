from pathlib import Path
import csv

import matplotlib.pyplot as plt
import numpy as np
from scipy.integrate import solve_ivp, trapezoid

M, G, ARM = 1.5, 9.81, 0.25
I = np.array([0.025, 0.025, 0.045])
KF, KQ, JR, TR = 1e-5, 1.5e-7, 2e-5, 0.05
MIXER = np.array([[1, 1, 1, 1], [0, -ARM, 0, ARM],
                  [-ARM, 0, ARM, 0], [-KQ/KF, KQ/KF, -KQ/KF, KQ/KF]])
# Illustrative 4S, 5 Ah pack from the team notes and assumed losses.
NOMINAL_VOLTAGE, CAPACITY_AH = 14.8, 5.0
USABLE_FRACTION, DRIVE_EFFICIENCY = 0.8, 0.7
OUT = Path("ae352_results")


def segment(t, start, duration, displacement):
    """Quintic displacement, velocity and acceleration."""
    u = np.clip((t - start) / duration, 0, 1)
    return displacement * np.array([
        10*u**3 - 15*u**4 + 6*u**5,
        (30*u**2 - 60*u**3 + 30*u**4) / duration,
        (60*u - 180*u**2 + 120*u**3) / duration**2,
    ])


def reference(t, mission):
    if mission == "hover":
        return np.array([0., 0., 1.]), np.zeros(3), np.zeros(3), 0.
    if mission == "circle":
        a = 0.25*t
        return (np.array([2*np.cos(a), 2*np.sin(a), 1.]),
                0.5*np.array([-np.sin(a), np.cos(a), 0]),
                -0.125*np.array([np.cos(a), np.sin(a), 0]), 0.)
    x = segment(t, 8, 5, 5)
    y = segment(t, 27, 5, 5)
    z = segment(t, 1, 5, 1)
    yaw = segment(t, 16, 8, np.pi/2)[0]
    if t >= 36:
        # Ramp to 0.008 m/s over two seconds with continuous acceleration.
        elapsed = t - 36
        u = min(elapsed / 2, 1)
        z = np.array([
            1 - 0.016*(u**3 - 0.5*u**4) - 0.008*max(elapsed-2, 0),
            -0.008*(3*u**2 - 2*u**3),
            -0.004*(6*u-6*u**2),
        ])
    position, velocity, acceleration = np.array([x, y, z]).T
    return position, velocity, acceleration, yaw


def command(t, state, mission):
    pos, vel, angles, rates, omega = np.split(state[:16], [3, 6, 9, 12])
    roll, pitch, yaw = angles
    des_pos, des_vel, des_acc, des_yaw = reference(t, mission)
    ax, ay, az = des_acc + 1.5*(des_pos-pos) + 2*(des_vel-vel)
    tilt = np.array([np.sin(yaw)*ax - np.cos(yaw)*ay,
                     np.cos(yaw)*ax + np.sin(yaw)*ay]) / G
    limit = np.deg2rad(25)
    yaw_error = (des_yaw-yaw+np.pi) % (2*np.pi) - np.pi
    error = np.r_[np.clip(tilt, -limit, limit)-angles[:2], yaw_error]
    moments = I*(25*error-8*rates)
    thrust = M*max(G+az, 0)/max(np.cos(roll)*np.cos(pitch), 0.2)
    target = np.sqrt(np.maximum(np.linalg.solve(MIXER, np.r_[thrust, moments]), 0)/KF)
    return np.maximum(KQ*omega**2 + JR*(target-omega)/TR, 0)


def dynamics(t, state, mission):
    _, vel, angles, rates, omega = np.split(state[:16], [3, 6, 9, 12])
    thrust, *moments = MIXER @ (KF*omega**2)
    torque = command(t, state, mission)
    sr, sp, sy = np.sin(angles)
    cr, cp, cy = np.cos(angles)
    p, q, r = rates
    coupled = q*sr+r*cr
    accel = thrust/M*np.array([cy*sp*cr+sy*sr, sy*sp*cr-cy*sr, cp*cr])
    accel[2] -= G
    # Normal support for the level initial ground phase.
    if mission == "combined" and t < 36 and state[2] <= 0 and vel[2] <= 0:
        accel[2] = max(accel[2], 0)
    return np.r_[vel, accel, p+sp/cp*coupled, q*cr-r*sr, coupled/cp,
                 (moments-np.cross(rates, I*rates))/I,
                 (torque-KQ*omega**2)/JR, torque@omega/3600]


def touchdown(t, state, mission):
    return state[2] if t >= 36 else 1.0


touchdown.terminal = True
touchdown.direction = -1


def simulate(mission, max_step=0.05):
    duration = {"hover": 120, "circle": 60, "combined": 175}[mission]
    initial = np.zeros(17)
    initial[:3], initial[3:6], _, _ = reference(0, mission)
    initial[12:16] = np.sqrt(M*G/(4*KF))
    sol = solve_ivp(dynamics, (0, duration), initial, args=(mission,),
                    max_step=max_step, atol=1e-9, rtol=1e-7,
                    dense_output=True,
                    events=touchdown if mission == "combined" else None)
    if not sol.success or (mission == "combined" and not sol.t_events[0].size):
        raise RuntimeError("Simulation failed to reach the expected endpoint")
    t = np.r_[np.arange(0, sol.t[-1], 0.02), sol.t[-1]]
    return t, sol.sol(t).T


def metrics(mission, t, s):
    speed = np.linalg.norm(s[:, 3:5], axis=1)
    usable_wh = NOMINAL_VOLTAGE * CAPACITY_AH * USABLE_FRACTION
    battery_wh = s[-1, 16] / DRIVE_EFFICIENCY
    torque = np.array([command(ti, state, mission) for ti, state in zip(t, s)])
    results = {
        "Duration (s)": t[-1],
        "Shaft energy (Wh)": s[-1, 16],
        "Estimated battery energy (Wh)": battery_wh,
        "Estimated usable energy remaining (Wh)": usable_wh - battery_wh,
        "Peak rotor speed (rad/s)": np.max(s[:, 12:16]),
        "Peak motor torque (N m)": np.max(torque),
    }
    if mission != "combined":
        results["Maximum altitude error (m)"] = np.max(abs(s[:, 2]-1))
    if mission == "circle":
        radius = np.linalg.norm(s[:, :2], axis=1)
        results.update({"Minimum radius (m)": min(radius), "Maximum radius (m)": max(radius),
                        "Minimum speed (m/s)": min(speed), "Maximum speed (m/s)": max(speed)})
    if mission == "combined":
        for leg, start, axis in [(1, 8, 0), (2, 27, 1)]:
            mask = (t >= start) & (t <= start+5)
            states = s[mask]
            results[f"Leg {leg} displacement (m)"] = states[-1, axis]-states[0, axis]
            results[f"Leg {leg} mean speed (m/s)"] = trapezoid(speed[mask], t[mask])/5
            results[f"Leg {leg} maximum cross-track error (m)"] = np.max(
                abs(states[:, 1-axis] - (0 if leg == 1 else 5)))
            results[f"Leg {leg} maximum altitude error (m)"] = np.max(abs(states[:, 2]-1))
        def at(second):
            return np.argmin(abs(t-second))

        yaw_hold = (t >= 16) & (t <= 27)
        results.update({
            "Altitude before leg 1 (m)": s[at(8), 2],
            "Speed before yaw (m/s)": speed[at(16)],
            "Yaw change (deg)": np.rad2deg(s[at(27), 8]-s[at(16), 8]),
            "Maximum yaw-hold drift (m)": np.max(np.linalg.norm(
                s[yaw_hold, :2]-s[at(16), :2], axis=1)),
            "Speed before descent (m/s)": speed[at(36)],
            "Touchdown vertical speed (m/s)": abs(s[-1, 5]),
            "Maximum descent speed (m/s)": np.max(abs(s[t >= 36, 5])),
        })
    return results


def plot(mission, t, s):
    target = np.array([reference(ti, mission)[0] for ti in t])
    fig, axes = plt.subplots(1, 3, figsize=(7.2, 2.55), layout="constrained")
    for i, label in enumerate("xyz"):
        line, = axes[0].plot(t, s[:, i], label=label)
        axes[0].plot(t, target[:, i], "--", color=line.get_color(), alpha=0.7)
    for i, label in enumerate(("Roll", "Pitch", "Yaw")):
        axes[1].plot(t, np.rad2deg(s[:, 6+i]), label=label)
    axes[2].plot(t, s[:, 16])
    for ax, ylabel in zip(axes, ("Position (m)", "Attitude (deg)", "Shaft energy (Wh)")):
        ax.set(xlabel="Time (s)", ylabel=ylabel)
        ax.locator_params(nbins=5)
        ax.grid(alpha=0.25)
    axes[0].legend()
    axes[1].legend()
    fig.savefig(OUT / f"{mission}_final.pdf")
    plt.close(fig)


def main():
    OUT.mkdir(exist_ok=True)
    with (OUT / "metrics.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["Mission", "Metric", "Value"])
        for mission in ("hover", "circle", "combined"):
            t, s = simulate(mission)
            plot(mission, t, s)
            for label, value in metrics(mission, t, s).items():
                writer.writerow([mission, label, f"{value:.8g}"])
                print(f"{mission} | {label} | {value:.8g}", flush=True)


if __name__ == "__main__":
    main()
