def world_to_cockpit_local(
    pose: CameraPose,
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    cy, sy = math.cos(pose.heading_rad), math.sin(pose.heading_rad)
    cp, sp = math.cos(pose.pitch_rad), math.sin(pose.pitch_rad)
    cb, sb = math.cos(pose.bank_rad), math.sin(pose.bank_rad)
    ax = (cy * cp, sp, sy * cp)
    ay = (-cy * sp * cb - sy * sb, cp * cb, -sy * sp * cb + cy * sb)
    az = (cy * sp * sb - sy * cb, -cp * sb, sy * sp * sb + cy * cb)

    def project(vx: float, vy: float, vz: float) -> tuple[float, float, float]:
        return (
            ax[0] * vx + ax[1] * vy + ax[2] * vz,
            ay[0] * vx + ay[1] * vy + ay[2] * vz,
            az[0] * vx + az[1] * vy + az[2] * vz,
        )

    local_eye = project(pose.px - pose.self_x, pose.py - pose.self_y, pose.pz - pose.self_z)
    local_x = project(pose.xx, pose.xy, pose.xz)
    local_y = project(pose.yx, pose.yy, pose.yz)
    local_z = project(pose.zx, pose.zy, pose.zz)
    return (local_eye, local_x, local_y, local_z)
