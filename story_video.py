import asyncio
import math
import os
import random
import shutil
import subprocess
import tempfile
from typing import List, Tuple

import edge_tts
from PIL import Image, ImageDraw, ImageFilter

WIDTH = 1080
HEIGHT = 1920
FPS = 24
VOICE = "ar-SA-HamedNeural"

STORY_SEGMENTS = [
    (
        "في قلب الصحراء الممتدة، وبين أطلال الحضارات القديمة، كانوا يمشون بخطوات ثابتة تحت سماء مثقلة بالغيوم.",
        4.8,
    ),
    (
        "ومع هبوب الهواء ووقع المطر ووميض البرق وصوت الرعد، يواصلون المسير بوقار واليد تتحرك بالكلمة الصادقة.",
        4.8,
    ),
    (
        "تحت النجوم اللامعة، تبقى خطواتهم شاهدة على الصبر والنور الذي لا ينطفئ.",
        4.2,
    ),
]


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lightning_intensity(t: float) -> float:
    """
    يحسب شدة وميض البرق (0.0 .. 1.0) في لحظات محددة لإضاءة السماء والغيوم والأفق.
    """
    flashes = [
        (3.4, 0.22),
        (3.62, 0.14),
        (8.1, 0.25),
        (8.38, 0.16),
        (12.2, 0.20),
    ]
    val = 0.0
    for start, dur in flashes:
        if start <= t <= start + dur:
            x = (t - start) / dur
            pulse = math.sin(math.pi * x) ** 1.6
            val = max(val, pulse)
    return clamp(val, 0.0, 1.0)


def build_ambient_audio(duration: float, out_amb_mp3: str) -> bool:
    """
    يولد صوتاً سينمائياً مدمجاً (هواء + مطر + رعد) عبر FFmpeg.
    """
    if not shutil.which("ffmpeg"):
        return False

    dur_str = f"{max(4.0, duration):.2f}"
    filter_complex = (
        f"anoisesrc=color=pink:amplitude=0.14:duration={dur_str},highpass=f=900,lowpass=f=4500,volume=0.45[rain];"
        f"anoisesrc=color=brown:amplitude=0.22:duration={dur_str},lowpass=f=240,volume=0.55[wind];"
        f"anoisesrc=color=brown:amplitude=0.65:duration={dur_str},lowpass=f=110,"
        f"volume='0.02+1.8*between(t,3.6,5.2)*sin(PI*(t-3.6)/1.6)+1.9*between(t,8.3,10.0)*sin(PI*(t-8.3)/1.7)':eval=frame[thunder];"
        f"[rain][wind][thunder]amix=inputs=3:duration=first:dropout_transition=2,volume=0.85[amb]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-filter_complex",
        filter_complex,
        "-map",
        "[amb]",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        out_amb_mp3,
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return res.returncode == 0 and os.path.exists(out_amb_mp3) and os.path.getsize(out_amb_mp3) > 0


async def synthesize_narration_and_mix(
    segments: List[Tuple[str, float]],
    out_mp3: str,
) -> Tuple[List[Tuple[str, float, float]], float]:
    """
    يولد التعليق الصوتي عبر edge-tts ويمزجه مع صوت الهواء والمطر والرعد.
    """
    timed_segments: List[Tuple[str, float, float]] = []
    current_t = 0.0
    narration_file = ""

    with tempfile.TemporaryDirectory() as tmpdir:
        part_files = []
        for idx, (text, fallback_dur) in enumerate(segments):
            part_path = os.path.join(tmpdir, f"part_{idx}.mp3")
            duration = fallback_dur
            try:
                communicate = edge_tts.Communicate(text=text, voice=VOICE)
                await communicate.save(part_path)
                probe = subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        part_path,
                    ],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                parsed = float(probe.stdout.strip())
                if parsed > 0.2:
                    duration = parsed
                    part_files.append(part_path)
            except Exception:
                pass

            timed_segments.append((text, current_t, current_t + duration))
            current_t += duration + 0.35

        total_dur = max(10.0, current_t + 0.8)

        if part_files and shutil.which("ffmpeg"):
            narration_file = os.path.join(tmpdir, "narration_only.mp3")
            list_file = os.path.join(tmpdir, "concat.txt")
            silence_file = os.path.join(tmpdir, "silence.mp3")
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=24000:cl=mono",
                    "-t",
                    "0.35",
                    "-q:a",
                    "4",
                    silence_file,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            with open(list_file, "w", encoding="utf-8") as f:
                for i, pf in enumerate(part_files):
                    f.write(f"file '{pf}'\n")
                    if os.path.exists(silence_file) and i < len(part_files) - 1:
                        f.write(f"file '{silence_file}'\n")

            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    list_file,
                    "-c:a",
                    "libmp3lame",
                    "-b:a",
                    "128k",
                    narration_file,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

        amb_file = os.path.join(tmpdir, "ambient.mp3")
        has_amb = build_ambient_audio(total_dur, amb_file)
        has_nar = os.path.exists(narration_file) and os.path.getsize(narration_file) > 0

        if shutil.which("ffmpeg"):
            if has_nar and has_amb:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-i",
                        narration_file,
                        "-i",
                        amb_file,
                        "-filter_complex",
                        "[0:a]volume=1.35[v];[1:a]volume=0.52[a];[v][a]amix=inputs=2:duration=longest:dropout_transition=2[out]",
                        "-map",
                        "[out]",
                        "-c:a",
                        "libmp3lame",
                        "-b:a",
                        "128k",
                        out_mp3,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            elif has_nar:
                shutil.copyfile(narration_file, out_mp3)
            elif has_amb:
                shutil.copyfile(amb_file, out_mp3)

    return timed_segments, total_dur


def speech_activity_and_mouth_pulse(t: float, timed_segments: List[Tuple[str, float, float]]) -> Tuple[float, float]:
    speaking = 0.0
    local_t = 0.0
    for _, start_t, end_t in timed_segments:
        if start_t <= t <= end_t:
            seg_len = max(0.1, end_t - start_t)
            prog = (t - start_t) / seg_len
            envelope = math.sin(math.pi * clamp(prog, 0.0, 1.0)) ** 0.35
            speaking = clamp(0.65 + 0.35 * envelope, 0.0, 1.0)
            local_t = t - start_t
            break

    syllable_wave = 0.5 + 0.5 * math.sin(local_t * 13.5)
    cadence_wave = 0.5 + 0.5 * math.sin(local_t * 5.2 + 0.8)
    mouth_pulse = speaking * (0.35 + 0.65 * (syllable_wave * 0.7 + cadence_wave * 0.3))
    return speaking, clamp(mouth_pulse, 0.0, 1.0)


def draw_ancient_civilization_and_trees(
    canvas: Image.Image,
    horizon_y: float,
    t: float,
    flash: float,
) -> Image.Image:
    """
    يرسم معالم حضارة قديمة وأشجاراً تتمايل مع حركة الهواء، مع إزاحة بصرية توحي بالمسير في الصحراء.
    """
    scroll_x = (t * 28.0) % WIDTH
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    arch_r = int(38 + 55 * flash)
    arch_g = int(33 + 58 * flash)
    arch_b = int(42 + 72 * flash)
    arch_col = (arch_r, arch_g, arch_b, 235)

    # أطلال ومبانٍ قديمة تتحرك ببطء مع السير
    buildings = [
        (80, horizon_y - 95, 110, 115, True),
        (195, horizon_y - 68, 85, 88, False),
        (285, horizon_y - 52, 65, 72, False),
        (710, horizon_y - 62, 78, 82, False),
        (795, horizon_y - 108, 125, 128, True),
        (925, horizon_y - 75, 92, 95, False),
    ]
    for bx, by, bw, bh, has_dome in buildings:
        draw.rectangle([bx, by, bx + bw, by + bh], fill=arch_col)
        win_col = (22, 20, 28, 190)
        for wx in range(int(bx + 18), int(bx + bw - 18), 28):
            draw.rectangle([wx, by + 22, wx + 12, by + 44], fill=win_col)
        if has_dome:
            dome_r = bw * 0.45
            d_cx = bx + bw * 0.5
            draw.pieslice(
                [d_cx - dome_r, by - dome_r, d_cx + dome_r, by + dome_r],
                start=180,
                end=360,
                fill=arch_col,
            )

    # أشجار متحركة بالهواء على جانبي المشهد
    trees = [
        (125, horizon_y + 45, 290, -1.0, 0.0),
        (240, horizon_y + 55, 210, -0.7, 1.2),
        (865, horizon_y + 42, 275, 1.0, 2.1),
        (975, horizon_y + 60, 195, 0.8, 0.7),
    ]
    leaf_col = (
        int(24 + 48 * flash),
        int(36 + 56 * flash),
        int(32 + 64 * flash),
        245,
    )
    trunk_col = (
        int(44 + 45 * flash),
        int(32 + 40 * flash),
        int(26 + 38 * flash),
        250,
    )

    for tx, ty, th, lean, ph in trees:
        sway = (math.sin(t * 1.85 + ph) * 18.0 + math.cos(t * 3.2 + ph) * 6.0) * lean
        mid_x = tx + sway * 0.45
        mid_y = ty - th * 0.52
        top_x = tx + sway
        top_y = ty - th

        draw.line([(tx, ty), (mid_x, mid_y), (top_x, top_y)], fill=trunk_col, width=14)

        for b_idx in range(-2, 3):
            b_angle = -math.pi * 0.5 + b_idx * 0.42 + math.sin(t * 2.3 + ph + b_idx) * 0.14
            b_len = th * (0.28 if abs(b_idx) < 2 else 0.22)
            end_x = top_x + math.cos(b_angle) * b_len
            end_y = top_y + math.sin(b_angle) * b_len
            draw.line([(top_x, top_y + 12), (end_x, end_y)], fill=trunk_col, width=7)
            cr = 34 + (2 - abs(b_idx)) * 8
            draw.ellipse([end_x - cr, end_y - cr * 0.75, end_x + cr, end_y + cr * 0.75], fill=leaf_col)

        draw.ellipse([top_x - 56, top_y - 42, top_x + 56, top_y + 32], fill=leaf_col)

    # تموج خفيف لرمال الصحراء تحت الأقدام مع حركة المشي
    sand_col = (
        int(62 + 48 * flash),
        int(46 + 42 * flash),
        int(34 + 38 * flash),
        120,
    )
    for r_i in range(4):
        ry = horizon_y + 125 + r_i * 42
        pts = []
        for x in range(-60, WIDTH + 120, 60):
            wx = ((x - scroll_x * (0.7 + r_i * 0.25)) % (WIDTH + 180)) - 90
            wy = ry + math.sin(x * 0.01 + t * 2.0 + r_i) * 5.0
            pts.append((wx, wy))
        if len(pts) >= 2:
            draw.line(pts, fill=sand_col, width=3)

    return Image.alpha_composite(canvas.convert("RGBA"), layer.filter(ImageFilter.GaussianBlur(radius=1.0))).convert("RGB")


def build_sky_clouds_lightning_and_rain(t: float) -> Tuple[Image.Image, float, float]:
    """
    يرسم سماء مغيمة مع نجوم تلمع، غيوماً تتحرك، وميض برق، وخطوط مطر، وكثبان صحراوية متحركة.
    """
    flash = lightning_intensity(t)
    walk_scroll = t * 55.0
    drift_y = math.cos(t * 0.16) * 8.0

    top_rgb = (
        int(10 + 95 * flash),
        int(15 + 108 * flash),
        int(30 + 135 * flash),
    )
    mid_rgb = (
        int(24 + 85 * flash),
        int(32 + 95 * flash),
        int(52 + 118 * flash),
    )
    hor_rgb = (
        int(74 + 75 * flash),
        int(52 + 68 * flash),
        int(38 + 78 * flash),
    )

    img = Image.new("RGB", (WIDTH, HEIGHT), top_rgb)
    draw = ImageDraw.Draw(img)

    horizon_y = int(HEIGHT * 0.65 + drift_y * 0.35)
    for y in range(0, horizon_y + 40, 4):
        ratio = clamp(y / max(1, horizon_y), 0.0, 1.0)
        if ratio < 0.65:
            k = ratio / 0.65
            r = int(lerp(top_rgb[0], mid_rgb[0], k))
            g = int(lerp(top_rgb[1], mid_rgb[1], k))
            b = int(lerp(top_rgb[2], mid_rgb[2], k))
        else:
            k = (ratio - 0.65) / 0.35
            r = int(lerp(mid_rgb[0], hor_rgb[0], k))
            g = int(lerp(mid_rgb[1], hor_rgb[1], k))
            b = int(lerp(mid_rgb[2], hor_rgb[2], k))
        draw.rectangle([0, y, WIDTH, y + 4], fill=(r, g, b))

    # نجوم تلمع في السماء
    rng = random.Random(42)
    star_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(star_layer)
    for _ in range(125):
        sx = rng.uniform(25, WIDTH - 25)
        sy = rng.uniform(35, horizon_y - 110)
        rad = rng.uniform(1.3, 3.6)
        phase = rng.uniform(0.0, math.tau)
        twinkle = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 3.4 + phase))
        alpha = int(clamp(240 * twinkle * (1.0 - 0.55 * flash), 25, 245))
        sdraw.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=(255, 248, 225, alpha))
        if rad > 2.6 and twinkle > 0.78:
            sdraw.line([(sx - rad * 2.2, sy), (sx + rad * 2.2, sy)], fill=(255, 248, 225, int(alpha * 0.55)), width=1)
            sdraw.line([(sx, sy - rad * 2.2), (sx, sy + rad * 2.2)], fill=(255, 248, 225, int(alpha * 0.55)), width=1)

    img = Image.alpha_composite(img.convert("RGBA"), star_layer).convert("RGB")

    # غيوم متحركة في السماء المغيمة
    cloud_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(cloud_layer)
    cloud_rng = random.Random(108)
    for _ in range(14):
        base_cx = cloud_rng.uniform(-150, WIDTH + 250)
        speed = cloud_rng.uniform(18.0, 42.0)
        cx = ((base_cx + t * speed) % (WIDTH + 420)) - 210
        cy = cloud_rng.uniform(70, horizon_y - 140)
        cw = cloud_rng.uniform(160, 310)
        ch = cloud_rng.uniform(42, 78)
        c_alpha = int(clamp(95 + 85 * flash, 75, 195))
        c_rgb = (
            int(38 + 145 * flash),
            int(44 + 155 * flash),
            int(62 + 185 * flash),
            c_alpha,
        )
        cdraw.ellipse([cx - cw * 0.5, cy - ch * 0.5, cx + cw * 0.5, cy + ch * 0.5], fill=c_rgb)
        cdraw.ellipse([cx - cw * 0.25, cy - ch * 0.75, cx + cw * 0.35, cy + ch * 0.35], fill=c_rgb)

    if flash > 0.12:
        bolt_x = WIDTH * 0.72 + math.sin(t * 7.0) * 15.0
        bolt_y = 60.0
        pts = [(bolt_x, bolt_y)]
        b_rng = random.Random(int(t * 10))
        for _ in range(1, 7):
            bolt_x += b_rng.uniform(-38, 38)
            bolt_y += 65.0
            pts.append((bolt_x, bolt_y))
        b_alpha = int(clamp(235 * flash, 0, 240))
        cdraw.line(pts, fill=(240, 248, 255, b_alpha), width=6)

    img = Image.alpha_composite(img.convert("RGBA"), cloud_layer.filter(ImageFilter.GaussianBlur(radius=14))).convert("RGB")

    # حضارة قديمة وأشجار متحركة
    img = draw_ancient_civilization_and_trees(img, float(horizon_y), t, flash)

    # كثبان صحراوية منحنية تتحرك مع خطوات السير
    dune_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dune_layer)
    near_dune = []
    dune_col = (
        int(34 + 36 * flash),
        int(25 + 32 * flash),
        int(22 + 38 * flash),
        255,
    )
    for x in range(-40, WIDTH + 80, 40):
        wx = x
        wy = horizon_y + 42 + 24 * math.sin((x + walk_scroll) * 0.0045 + 2.1) + drift_y * 0.5
        near_dune.append((wx, wy))
    near_dune.extend([(WIDTH + 80, HEIGHT), (-40, HEIGHT)])
    ddraw.polygon(near_dune, fill=dune_col)
    img = Image.alpha_composite(img.convert("RGBA"), dune_layer.filter(ImageFilter.GaussianBlur(radius=1.5))).convert("RGB")

    # مطر خفيف مائل مع الهواء
    rain_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(rain_layer)
    rain_rng = random.Random(77)
    wind_dx = -16.0 + math.sin(t * 1.6) * 5.0
    drop_len = 28.0
    for _ in range(95):
        rx_base = rain_rng.uniform(0, WIDTH + 120)
        ry_base = rain_rng.uniform(0, HEIGHT)
        rx = (rx_base + t * (-190.0 + wind_dx * 2.0)) % (WIDTH + 120) - 60
        ry = (ry_base + t * 1350.0) % HEIGHT
        rdraw.line([(rx, ry), (rx + wind_dx * 0.45, ry + drop_len)], fill=(205, 222, 245, 58), width=2)

    img = Image.alpha_composite(img.convert("RGBA"), rain_layer).convert("RGB")
    return img, float(horizon_y), flash


def draw_walking_robed_figure(
    canvas: Image.Image,
    cx: float,
    base_y: float,
    scale: float,
    t: float,
    phase_offset: float,
    speaking: float,
    mouth_pulse: float,
    flash: float = 0.0,
    hand_side: int = 1,
    robe_tint: Tuple[int, int, int] = (116, 76, 42),
    tunic_tint: Tuple[int, int, int] = (222, 210, 188),
    turban_tint: Tuple[int, int, int] = (54, 92, 68),
) -> None:
    """
    يرسم شخصية تمشي في الصحراء مشياً طبيعياً (حركة رجلين وخطوات + ارتفاع وهبوط طبيعي للجسم +
    حركة الرأس واليد والحلك) مع عباءة ورداء وعمامة ووجه مضيء بهالة ناعمة.
    """
    # إيقاع المشي الطبيعي (خطوتان في كل دورة كاملة)
    walk_freq = 4.6
    stride_phase = t * walk_freq + phase_offset

    # حركة تقدم/تراجع أفقية طفيفة في المكان تعطي إحساس الخطوة مع بقاء الشخصية في إطار المشهد
    step_forward_x = math.sin(stride_phase) * (14.0 * scale)
    # هبوط وصعود طبيعي للجسم مع كل خطوة
    walk_bob_y = abs(math.sin(stride_phase)) * (8.5 * scale)
    # تمايل جانبي خفيف للجسم أثناء نقل الوزن بين القدمين
    body_sway = math.cos(stride_phase) * (8.5 * scale)

    hip_x = cx + step_forward_x * 0.45 + body_sway * 0.35
    hip_y = base_y - 118 * scale - walk_bob_y

    shoulder_x = cx + step_forward_x * 0.65 + body_sway * 0.85
    shoulder_y = base_y - 312 * scale - walk_bob_y * 1.1

    # حركة الرأس: اتزان مع خطوات المشي + إمالة خفيفة مع الكلام
    head_tilt = math.sin(stride_phase * 0.5 + phase_offset) * 0.045 + math.sin(t * 1.5 + phase_offset) * (0.04 * speaking)
    head_nod = math.sin(stride_phase * 2.0) * (2.5 * scale) + math.sin(t * 3.1 + phase_offset) * (3.5 * scale * speaking)
    head_x = shoulder_x + math.sin(head_tilt) * (42.0 * scale)
    head_y = shoulder_y - 74.0 * scale + head_nod

    r_col = (
        int(clamp(robe_tint[0] + 28 * flash, 0, 255)),
        int(clamp(robe_tint[1] + 28 * flash, 0, 255)),
        int(clamp(robe_tint[2] + 34 * flash, 0, 255)),
    )
    tu_col = (
        int(clamp(tunic_tint[0] + 18 * flash, 0, 255)),
        int(clamp(tunic_tint[1] + 18 * flash, 0, 255)),
        int(clamp(tunic_tint[2] + 20 * flash, 0, 255)),
    )
    tb_col = (
        int(clamp(turban_tint[0] + 24 * flash, 0, 255)),
        int(clamp(turban_tint[1] + 26 * flash, 0, 255)),
        int(clamp(turban_tint[2] + 24 * flash, 0, 255)),
    )

    fig_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fig_layer)

    # 1. حركة الرجلين والقدمين أثناء المشي الطبيعي
    leg_len = 114 * scale
    leg_w = max(8, int(22 * scale))

    # الرجل اليسرى واليمنى بحركة متعاكسة
    for leg_idx, side_sign in enumerate((-1.0, 1.0)):
        l_phase = stride_phase + (0.0 if leg_idx == 0 else math.pi)
        # حركة خطوة للأمام والخلف
        stride_x = math.sin(l_phase) * (34.0 * scale)
        # رفع القدم عند تحركها للأمام (مرحلة التأرجح)
        foot_lift = max(0.0, math.cos(l_phase)) * (22.0 * scale)

        l_hip_x = hip_x + side_sign * (22 * scale)
        l_hip_y = hip_y
        foot_x = l_hip_x + stride_x
        foot_y = base_y - foot_lift

        # مفصل الركبة يميل للأمام قليلاً أثناء الخطوة
        knee_x = (l_hip_x + foot_x) * 0.5 + (10.0 * scale if stride_x > 0 else -4.0 * scale)
        knee_y = (l_hip_y + foot_y) * 0.5 - foot_lift * 0.35

        # رسم الساق والقدم (نعل/حذاء صحراوي بسيط)
        fdraw.line([(l_hip_x, l_hip_y), (knee_x, knee_y), (foot_x, foot_y)], fill=(*tu_col, 245), width=leg_w)
        fdraw.ellipse(
            [foot_x - 14 * scale, foot_y - 7 * scale, foot_x + 22 * scale, foot_y + 9 * scale],
            fill=(72, 46, 30, 245),
        )

    # غبار رملي خفيف تحت الأقدام أثناء المشي
    for d_i in range(4):
        dust_x = cx - (25 + d_i * 18) * scale + math.sin(stride_phase * 2.0 + d_i) * (10 * scale)
        dust_y = base_y - (3 + d_i * 4) * scale
        dust_r = (5 + d_i * 2) * scale
        fdraw.ellipse([dust_x - dust_r, dust_y - dust_r * 0.6, dust_x + dust_r, dust_y + dust_r * 0.6], fill=(185, 162, 132, 75))

    # 2. الرداء الداخلي وحزام الخصر
    tunic_top_w = 96 * scale
    tunic_bot_w = 148 * scale
    tunic_pts = [
        (shoulder_x - tunic_top_w * 0.5, shoulder_y),
        (shoulder_x + tunic_top_w * 0.5, shoulder_y),
        (hip_x + tunic_bot_w * 0.52, hip_y + 28 * scale),
        (hip_x - tunic_bot_w * 0.52, hip_y + 28 * scale),
    ]
    fdraw.polygon(tunic_pts, fill=(*tu_col, 248))

    for fold_i in range(-2, 3):
        fx_top = shoulder_x + fold_i * (15 * scale)
        fx_bot = hip_x + fold_i * (22 * scale) + math.sin(stride_phase + fold_i) * (4 * scale)
        fdraw.line(
            [(fx_top, shoulder_y + 18 * scale), (fx_bot, hip_y + 22 * scale)],
            fill=(145, 130, 110, 110),
            width=max(2, int(3 * scale)),
        )

    belt_y = shoulder_y + 108 * scale
    belt_half_w = 54 * scale
    fdraw.rectangle(
        [shoulder_x - belt_half_w, belt_y - 9 * scale, shoulder_x + belt_half_w, belt_y + 9 * scale],
        fill=(122, 46, 36, 235),
    )

    # العباءة الخارجية تتأرجح بنعومة مع خطوات المشي
    cloak_sway = body_sway * 1.15 + math.sin(stride_phase - 0.5) * (9 * scale)
    left_cloak = [
        (shoulder_x - 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x - 106 * scale + cloak_sway * 0.5, shoulder_y + 105 * scale),
        (hip_x - 128 * scale + cloak_sway, hip_y + 22 * scale),
        (hip_x - 36 * scale + cloak_sway * 0.4, hip_y + 24 * scale),
        (shoulder_x - 24 * scale, shoulder_y + 125 * scale),
    ]
    right_cloak = [
        (shoulder_x + 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x + 106 * scale + cloak_sway * 0.5, shoulder_y + 105 * scale),
        (hip_x + 128 * scale + cloak_sway, hip_y + 22 * scale),
        (hip_x + 36 * scale + cloak_sway * 0.4, hip_y + 24 * scale),
        (shoulder_x + 24 * scale, shoulder_y + 125 * scale),
    ]
    fdraw.polygon(left_cloak, fill=(*r_col, 248))
    fdraw.polygon(right_cloak, fill=(*r_col, 248))
    fdraw.line([left_cloak[1], left_cloak[2]], fill=(45, 28, 16, 135), width=max(2, int(4 * scale)))
    fdraw.line([right_cloak[1], right_cloak[2]], fill=(45, 28, 16, 135), width=max(2, int(4 * scale)))

    # 3. حركة اليد: تتحرك بإيماءة هادئة متناغمة مع المشي والكلام
    hand_swing = math.sin(stride_phase + math.pi) * (20 * scale) + speaking * math.sin(t * 4.5 + phase_offset) * (15 * scale)
    hand_lift = math.cos(t * 1.8 + phase_offset) * (16 * scale) + speaking * (22 * scale)

    active_sh_x = shoulder_x + hand_side * (56 * scale)
    active_sh_y = shoulder_y + 18 * scale
    elbow_x = active_sh_x + hand_side * (34 * scale) + hand_swing * 0.4
    elbow_y = active_sh_y + 50 * scale - hand_lift * 0.45
    hand_x = elbow_x + hand_side * (24 * scale) + hand_swing * 0.8
    hand_y = elbow_y - 36 * scale - hand_lift * 0.75

    arm_w = max(8, int(24 * scale))
    fdraw.line([(active_sh_x, active_sh_y), (elbow_x, elbow_y), (hand_x, hand_y)], fill=(*r_col, 245), width=arm_w)
    palm_r = 14 * scale
    fdraw.ellipse([hand_x - palm_r, hand_y - palm_r * 0.8, hand_x + palm_r, hand_y + palm_r * 0.8], fill=(224, 196, 162, 240))
    for f_idx in range(-1, 3):
        fx = hand_x + hand_side * (8 * scale) + f_idx * (4 * scale)
        fy = hand_y - (10 + f_idx * 2) * scale
        fdraw.line([(hand_x + hand_side * (4 * scale), hand_y - 4 * scale), (fx, fy)], fill=(224, 196, 162, 235), width=max(3, int(5 * scale)))

    # اليد الثانية تتأرجح طبيعياً بعكس خطوة الرجل المقابلة
    other_side = -hand_side
    o_sh_x = shoulder_x + other_side * (54 * scale)
    o_sh_y = shoulder_y + 20 * scale
    o_swing = math.sin(stride_phase) * (26 * scale)
    o_el_x = o_sh_x + other_side * (20 * scale) + o_swing * 0.5
    o_el_y = o_sh_y + 66 * scale
    o_hd_x = o_el_x + other_side * (14 * scale) + o_swing
    o_hd_y = o_el_y + 42 * scale
    fdraw.line([(o_sh_x, o_sh_y), (o_el_x, o_el_y), (o_hd_x, o_hd_y)], fill=(*r_col, 240), width=arm_w)
    fdraw.ellipse([o_hd_x - 12 * scale, o_hd_y - 10 * scale, o_hd_x + 12 * scale, o_hd_y + 10 * scale], fill=(224, 196, 162, 230))

    # وشاح العنق والعمة الواضحة فوق الرأس
    scarf_y = shoulder_y + 4 * scale
    fdraw.ellipse([shoulder_x - 56 * scale, scarf_y - 16 * scale, shoulder_x + 56 * scale, scarf_y + 22 * scale], fill=(*tb_col, 245))

    turban_y = head_y - 22 * scale
    fdraw.ellipse([head_x - 44 * scale, turban_y - 26 * scale, head_x + 44 * scale, turban_y + 18 * scale], fill=(*tb_col, 250))
    fdraw.line(
        [(head_x - 34 * scale, turban_y - 6 * scale), (head_x + 34 * scale, turban_y + 4 * scale)],
        fill=(*tu_col, 165),
        width=max(3, int(5 * scale)),
    )

    fig_layer = fig_layer.filter(ImageFilter.GaussianBlur(radius=1.0))

    # 4. الوجه المضيء وحركة الحلك (نبض منطقة الكلام المتزامن مع الصوت)
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)

    halo_r = (95 + 18 * speaking + 14 * mouth_pulse) * scale
    gdraw.ellipse([head_x - halo_r * 1.7, head_y - halo_r * 1.7, head_x + halo_r * 1.7, head_y + halo_r * 1.7], fill=(255, 214, 130, 62))
    gdraw.ellipse([head_x - halo_r * 1.15, head_y - halo_r * 1.15, head_x + halo_r * 1.15, head_y + halo_r * 1.15], fill=(255, 236, 180, 125))

    face_r = 35 * scale
    gdraw.ellipse([head_x - face_r, head_y - face_r * 1.05, head_x + face_r, head_y + face_r * 1.1], fill=(255, 252, 238, 235))

    mouth_y = head_y + 14 * scale + mouth_pulse * (3.5 * scale)
    mouth_rx = (9.0 + 7.5 * mouth_pulse) * scale
    mouth_ry = (4.5 + 8.5 * mouth_pulse) * scale
    if mouth_pulse > 0.08:
        mouth_alpha = int(clamp(100 + 145 * mouth_pulse, 0, 250))
        gdraw.ellipse([head_x - mouth_rx, mouth_y - mouth_ry, head_x + mouth_rx, mouth_y + mouth_ry], fill=(255, 255, 250, mouth_alpha))

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=21 * scale))

    composed = Image.alpha_composite(canvas.convert("RGBA"), fig_layer)
    composed = Image.alpha_composite(composed, glow_layer)
    canvas.paste(composed.convert("RGB"), (0, 0))


def render_frame(frame_idx: int, total_frames: int, timed_segments: List[Tuple[str, float, float]]) -> Image.Image:
    t = frame_idx / FPS
    speaking, mouth_pulse = speech_activity_and_mouth_pulse(t, timed_segments)

    frame, horizon_y, flash = build_sky_clouds_lightning_and_rain(t)

    ground_y = horizon_y + 215
    draw_walking_robed_figure(
        canvas=frame,
        cx=WIDTH * 0.37,
        base_y=ground_y,
        scale=1.05,
        t=t,
        phase_offset=0.0,
        speaking=speaking,
        mouth_pulse=mouth_pulse,
        flash=flash,
        hand_side=1,
        robe_tint=(116, 76, 42),
        tunic_tint=(222, 210, 188),
        turban_tint=(54, 92, 68),
    )
    draw_walking_robed_figure(
        canvas=frame,
        cx=WIDTH * 0.67,
        base_y=ground_y + 18,
        scale=0.92,
        t=t,
        phase_offset=1.6,
        speaking=speaking * 0.55,
        mouth_pulse=mouth_pulse * 0.55,
        flash=flash,
        hand_side=-1,
        robe_tint=(84, 66, 92),
        tunic_tint=(205, 196, 178),
        turban_tint=(68, 82, 102),
    )

    return frame


def main() -> None:
    out_video = "output_short.mp4"
    mixed_mp3 = "mixed_audio.mp3"

    timed_segments, total_duration = asyncio.run(synthesize_narration_and_mix(STORY_SEGMENTS, mixed_mp3))
    total_frames = int(math.ceil(total_duration * FPS))

    with tempfile.TemporaryDirectory() as tmpdir:
        for idx in range(total_frames):
            img = render_frame(idx, total_frames, timed_segments)
            img.save(os.path.join(tmpdir, f"frame_{idx:05d}.png"), format="PNG")

        frame_pattern = os.path.join(tmpdir, "frame_%05d.png")
        cmd = [
            "ffmpeg",
            "-y",
            "-framerate",
            str(FPS),
            "-i",
            frame_pattern,
        ]
        if os.path.exists(mixed_mp3) and os.path.getsize(mixed_mp3) > 0:
            cmd.extend(["-i", mixed_mp3])

        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "medium",
                "-crf",
                "20",
            ]
        )
        if os.path.exists(mixed_mp3) and os.path.getsize(mixed_mp3) > 0:
            cmd.extend(["-c:a", "aac", "-b:a", "128k", "-shortest"])

        cmd.append(out_video)
        subprocess.run(cmd, check=True)

    if os.path.exists(mixed_mp3):
        try:
            os.remove(mixed_mp3)
        except OSError:
            pass


if __name__ == "__main__":
    main()
