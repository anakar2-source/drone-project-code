import matplotlib.pyplot as plt
import numpy as np
from scipy.integrate import cumulative_trapezoid, solve_ivp


# SI units. Mass, inertias, and rotor coefficients are provisional.
MASS = 1.5
GRAVITY = 9.81
ARM = 0.250
INERTIA = np.array([0.025, 0.025, 0.045])
KF = 1.0e-5
KQ = 1.5e-7
JR = 2.0e-5
ROTOR_RESPONSE = 0.05

# Plus configuration from the team report.
# Maps individual rotor thrusts to total thrust and roll, pitch, yaw moments.
MIXER = np.array([
    [1.0, 1.0, 1.0, 1.0],
    [0.0, -ARM, 0.0, ARM],
    [-ARM, 0.0, ARM, 0.0],
    [-KQ / KF, KQ / KF, -KQ / KF, KQ / KF],
])


def reference(t, mission):
    """Return desired inertial position, velocity, and acceleration."""
    if mission == "hover":
        return np.array([0.0, 0.0, 1.0]), np.zeros(3), np.zeros(3)

    radius = 2.0
    angular_rate = 0.5 / radius
    angle = angular_rate * t
    radial = np.array([np.cos(angle), np.sin(angle), 0.0])
    tangent = np.array([-np.sin(angle), np.cos(angle), 0.0])

    return (
        radius * radial + np.array([0.0, 0.0, 1.0]),
        radius * angular_rate * tangent,
        -radius * angular_rate**2 * radial,
    )


def motor_command(t, state, mission):
    """Turn position and attitude errors into four motor torques."""
    position, velocity, angles, body_rates, rotor_speed = np.split(
        state, [3, 6, 9, 12]
    )
    roll, pitch, yaw = angles
    desired_position, desired_velocity, desired_acceleration = reference(t, mission)

    # Outer loop: position and velocity feedback.
    acceleration = (
        desired_acceleration
        + 1.5 * (desired_position - position)
        + 2.0 * (desired_velocity - velocity)
    )
    ax, ay, az = acceleration

    roll_command = (ax * np.sin(yaw) - ay * np.cos(yaw)) / GRAVITY
    pitch_command = (ax * np.cos(yaw) + ay * np.sin(yaw)) / GRAVITY
    tilt_limit = np.deg2rad(25.0)
    tilt_command = np.clip(
        [roll_command, pitch_command], -tilt_limit, tilt_limit
    )

    # Compensate for the reduction in vertical thrust when tilted.
    vertical_projection = max(np.cos(roll) * np.cos(pitch), 0.2)
    total_thrust = MASS * max(GRAVITY + az, 0.0) / vertical_projection

    # Inner loop: attitude feedback and body-rate damping.
    yaw_error = (-yaw + np.pi) % (2.0 * np.pi) - np.pi
    attitude_error = np.r_[tilt_command - angles[:2], yaw_error]
    moments = INERTIA * (25.0 * attitude_error - 8.0 * body_rates)

    # Allocate thrust, find the target rotor speeds, and command motor torque.
    rotor_thrust = np.linalg.solve(MIXER, np.r_[total_thrust, moments])
    desired_rotor_speed = np.sqrt(np.maximum(rotor_thrust, 0.0) / KF)
    aerodynamic_torque = KQ * rotor_speed**2
    speed_correction = JR * (desired_rotor_speed - rotor_speed) / ROTOR_RESPONSE

    return np.maximum(aerodynamic_torque + speed_correction, 0.0)


def dynamics(t, state, mission):
    """Evaluate the derivatives of the 16 states in the team report."""
    velocity = state[3:6]
    phi, theta, psi = state[6:9]
    p, q, r = state[9:12]
    rotor_speed = state[12:16]

    thrust, tx, ty, tz = MIXER @ (KF * rotor_speed**2)
    motor_torque = motor_command(t, state, mission)

    sin_phi, cos_phi = np.sin(phi), np.cos(phi)
    sin_theta, cos_theta = np.sin(theta), np.cos(theta)
    sin_psi, cos_psi = np.sin(psi), np.cos(psi)

    acceleration = np.array([
        thrust / MASS * (cos_psi * sin_theta * cos_phi + sin_psi * sin_phi),
        thrust / MASS * (sin_psi * sin_theta * cos_phi - cos_psi * sin_phi),
        thrust / MASS * cos_theta * cos_phi - GRAVITY,
    ])

    coupled_rate = q * sin_phi + r * cos_phi
    euler_rates = np.array([
        p + np.tan(theta) * coupled_rate,
        q * cos_phi - r * sin_phi,
        coupled_rate / cos_theta,
    ])

    ixx, iyy, izz = INERTIA
    angular_acceleration = np.array([
        (tx + (iyy - izz) * q * r) / ixx,
        (ty + (izz - ixx) * r * p) / iyy,
        (tz + (ixx - iyy) * p * q) / izz,
    ])

    rotor_acceleration = (motor_torque - KQ * rotor_speed**2) / JR
    return np.r_[
        velocity, acceleration, euler_rates,
        angular_acceleration, rotor_acceleration,
    ]


def simulate(mission):
    """Integrate the motion and calculate cumulative mechanical shaft energy."""
    duration = 120 if mission == "hover" else 60
    time = np.linspace(0.0, duration, duration * 50 + 1)

    initial_state = np.zeros(16)
    initial_state[:3], initial_state[3:6], _ = reference(0.0, mission)
    initial_state[12:16] = np.sqrt(MASS * GRAVITY / (4.0 * KF))

    solution = solve_ivp(
        dynamics,
        (0.0, duration),
        initial_state,
        args=(mission,),
        t_eval=time,
        max_step=0.05,
        rtol=1e-7,
        atol=1e-9,
    )
    if not solution.success:
        raise RuntimeError(solution.message)

    history = solution.y.T
    shaft_power = np.array([
        motor_command(t, state, mission) @ state[12:16]
        for t, state in zip(time, history)
    ])
    shaft_energy_wh = cumulative_trapezoid(
        shaft_power, time, initial=0.0
    ) / 3600.0
    return time, history, shaft_energy_wh


def plot_results(time, history, shaft_energy_wh, mission):
    """Display and save one compact, three-panel figure per mission."""
    target = np.array([reference(t, mission)[0] for t in time])
    fig, axes = plt.subplots(
        1, 3, figsize=(7.2, 2.35), layout="constrained"
    )

    for i, label in enumerate(("x", "y", "z")):
        line, = axes[0].plot(time, history[:, i], label=label)
        axes[0].plot(
            time, target[:, i], "--", color=line.get_color(), alpha=0.6
        )

    for i, label in enumerate(("Roll", "Pitch", "Yaw")):
        axes[1].plot(time, np.rad2deg(history[:, 6 + i]), label=label)

    axes[2].plot(time, shaft_energy_wh)

    for axis, title, ylabel in zip(
        axes,
        ("Position", "Attitude", "Shaft energy"),
        ("Position (m)", "Angle (deg)", "Energy (Wh)"),
    ):
        axis.set_title(title, fontsize=12)
        axis.set_xlabel("Time (s)", fontsize=11)
        axis.set_ylabel(ylabel, fontsize=11)
        axis.tick_params(labelsize=10)
        axis.locator_params(axis="both", nbins=5)
        axis.grid(alpha=0.25)

    axes[0].legend(loc="best", fontsize=10)
    axes[1].legend(loc="best", fontsize=10)

    filename = f"{mission}_preliminary.pdf"
    fig.savefig(filename, bbox_inches="tight", pad_inches=0.05)
    plt.show()
    plt.close(fig)
    print(f"Saved {filename}")


for mission in ("hover", "circle"):
    print(f"\nRunning {mission} simulation...", flush=True)
    time, history, shaft_energy_wh = simulate(mission)

    altitude_error = np.max(np.abs(history[:, 2] - 1.0))
    print(f"Duration: {time[-1]:.0f} s")
    print(f"Maximum altitude error: {altitude_error:.5e} m")

    if mission == "circle":
        radius = np.linalg.norm(history[:, :2], axis=1)
        speed = np.linalg.norm(history[:, 3:5], axis=1)
        print(f"Radius range: {radius.min():.5f} to {radius.max():.5f} m")
        print(f"Horizontal speed range: {speed.min():.5f} to {speed.max():.5f} m/s")

    print(f"Mechanical shaft energy: {shaft_energy_wh[-1]:.3f} Wh")
    plot_results(time, history, shaft_energy_wh, mission)