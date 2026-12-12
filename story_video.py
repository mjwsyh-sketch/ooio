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
FPS = 20
VOICE = "ar-SA-HamedNeural"
CHUNK_SECONDS = 30.0

# قصة شاملة من الولادة إلى الوفاة مع انتقال طبيعي بين المشي وجلسة الصباح تحت الشجرة مع الصحابة
STORY_SEGMENTS = [
    (
        "في مكة المكرمة، وُلد النبي محمد صلى الله عليه وآله في عام الفيل، فكان مولده نوراً وبداية رسالة رحمة وهداية للعالمين.",
        18.0,
    ),
    (
        "نشأ يتيماً في كنف جده عبد المطلب ثم عمه أبي طالب، وتربى في بادية العرب على الصدق والأمانة والوفاء بالعهد.",
        18.0,
    ),
    (
        "عُرف بين قومه بالصادق الأمين قبل البعثة، فكان يلجأ الناس إليه في حفظ أماناتهم وفصل خصوماتهم بحكمة وعدل.",
        18.0,
    ),
    (
        "ولما بلغ الأربعين، نزل عليه الوحي في غار حراء بكلمات اقرأ، فحمل أمانة التبليغ ودعا إلى عبادة الله وحده ونبذ الظلم والفساد.",
        20.0,
    ),
    (
        "واجه الأذى والشدائد في مكة بصبر عظيم وثبات يقيني، هو وأصحابه الذين صبروا على البلاء حتى أذن الله بالفرج.",
        20.0,
    ),
    (
        "ومع إشراقة الصباح وهدوء الطريق، اجتمع أصحابه حوله تحت ظل شجرة وارفة يستمعون إلى كلماته وحكمته في سكينة.",
        22.0,
    ),
    (
        "ثم كانت الهجرة المباركة إلى المدينة المنورة، حيث أرسى دعائم الأخوة والسلام، وبنى المسجد، وجمع القلوب على المحبة والتكافل.",
        22.0,
    ),
    (
        "وبعد سنوات من الكفاح والدعوة والحكمة، دخل مكة فاتحاً بالعفو والتسامح، قائلاً لأهلها: اذهبوا فأنتم الطلقاء.",
        22.0,
    ),
    (
        "وفي حجة الوداع خطب في الناس خطبته الجامعة، مؤكداً على حرمة الدماء والأموال والأعراض، وعلى المساواة وحسن المعاملة والتمسك بالكتاب والسنة.",
        24.0,
    ),
    (
        "وفي السنة الحادية عشرة للهجرة، اشتد به المرض في المدينة المنورة، فانتقل إلى الرفيق الأعلى راضياً مرضياً، تاركاً رسالة خالدة وذكراً عطراً لا يغيب.",
        24.0,
    ),
]


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def scene_mode_at(t: float, total_duration: float) -> Tuple[str, float]:
    """
    يحدد نمط المشهد:
    - 'walk': يمشون في البداية (حوالي أول 28% من الوقت)
    - 'morning_tree': يصير صبح وكاعدين جوه شجرة وملتمين عليه حوالي 10 صحابة مع صوت عصافير
    """
    walk_end = max(12.0, total_duration * 0.28)
    blend_window = 3.0
    if t < walk_end - blend_window:
        return "walk", 0.0
    if t < walk_end + blend_window:
        prog = clamp((t - (walk_end - blend_window)) / (2.0 * blend_window), 0.0, 1.0)
        return "transition", prog
    return "morning_tree", 1.0


def lightning_intensity(t: float, morning_mix: float) -> float:
    if morning_mix > 0.35:
        return 0.0
    period = 14.0
    local_t = t % period
    flashes = [
        (3.2, 0.22),
        (3.45, 0.14),
        (8.6, 0.24),
        (8.9, 0.15),
    ]
    val = 0.0
    for start, dur in flashes:
        if start <= local_t <= start + dur:
            x = (local_t - start) / dur
            pulse = math.sin(math.pi * x) ** 1.6
            val = max(val, pulse)
    return clamp(val * (1.0 - morning_mix * 2.5), 0.0, 1.0)


def build_ambient_audio(duration: float, morning_start: float, out_amb_mp3: str) -> bool:
    """
    يولد صوتاً مدمجاً: هواء ومطر ورعد في بداية المشي، وصوت عصافير ونسيم صباحي هادئ عند الجلوس تحت الشجرة.
    """
    if not shutil.which("ffmpeg"):
        return False

    dur_str = f"{max(6.0, duration):.2f}"
    m_start = max(2.0, min(duration - 2.0, morning_start))
    m_end = max(m_start + 1.0, duration)

    thunder_expr = (
        "0.02"
        "+1.8*between(mod(t,14),3.4,5.0)*sin(PI*(mod(t,14)-3.4)/1.6)"
        "+1.9*between(mod(t,14),8.8,10.5)*sin(PI*(mod(t,14)-8.8)/1.7)"
    )

    # صوت العصافير: نغمات تغريد متقطعة وعالية مفلترة تبدأ بعد التحول للصباح
    birds_expr = (
        f"0.22*between(t,{m_start:.2f},{m_end:.2f})*"
        "(0.5+0.5*sin(2*PI*3.7*t))*(0.5+0.5*sin(2*PI*1.3*t+0.7))"
    )

    filter_complex = (
        # هواء ومطر في فترة المشي (تخفت بعد الصباح)
        f"anoisesrc=color=pink:amplitude=0.14:duration={dur_str},highpass=f=900,lowpass=f=4500,"
        f"volume='0.45*(1-0.82*between(t,{m_start:.2f},{m_end:.2f}))'[rain];"
        f"anoisesrc=color=brown:amplitude=0.22:duration={dur_str},lowpass=f=240,"
        f"volume='0.52-0.25*between(t,{m_start:.2f},{m_end:.2f})'[wind];"
        f"anoisesrc=color=brown:amplitude=0.65:duration={dur_str},lowpass=f=110,"
        f"volume='({thunder_expr})*(1-between(t,{m_start:.2f},{m_end:.2f}))':eval=frame[thunder];"
        # صوت العصافير في فترة الصباح تحت الشجرة
        f"sine=frequency=2850:duration={dur_str},bandpass=f=2950:w=420,"
        f"volume='{birds_expr}':eval=frame[bird1];"
        f"sine=frequency=3420:duration={dur_str},bandpass=f=3450:w=480,"
        f"volume='0.18*between(t,{m_start:.2f},{m_end:.2f})*(0.5+0.5*sin(2*PI*5.2*t+1.4))*(0.5+0.5*sin(2*PI*0.9*t))':eval=frame[bird2];"
        f"[rain][wind][thunder][bird1][bird2]amix=inputs=5:duration=first:dropout_transition=2,volume=0.90[amb]"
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
                await asyncio.wait_for(communicate.save(part_path), timeout=25.0)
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
            current_t += duration + 0.45

        total_dur = max(60.0, current_t + 1.0)
        morning_start = max(12.0, total_dur * 0.28)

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
                    "0.45",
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
        has_amb = build_ambient_audio(total_dur, morning_start, amb_file)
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
    morning_mix: float,
) -> Image.Image:
    scroll_x = (t * 28.0 * (1.0 - morning_mix)) % WIDTH
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    arch_r = int(lerp(38, 125, morning_mix) + 55 * flash)
    arch_g = int(lerp(33, 102, morning_mix) + 58 * flash)
    arch_b = int(lerp(42, 82, morning_mix) + 72 * flash)
    arch_col = (arch_r, arch_g, arch_b, 235)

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
        win_col = (22, 20, 28, 190) if morning_mix < 0.5 else (85, 68, 52, 160)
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

    # أشجار الأفق الجانبية
    side_trees = [
        (125, horizon_y + 45, 250, -1.0, 0.0),
        (975, horizon_y + 60, 195, 0.8, 0.7),
    ]
    leaf_col = (
        int(lerp(24, 48, morning_mix) + 48 * flash),
        int(lerp(36, 118, morning_mix) + 56 * flash),
        int(lerp(32, 54, morning_mix) + 64 * flash),
        245,
    )
    trunk_col = (
        int(lerp(44, 88, morning_mix) + 45 * flash),
        int(lerp(32, 58, morning_mix) + 40 * flash),
        int(lerp(26, 38, morning_mix) + 38 * flash),
        250,
    )

    for tx, ty, th, lean, ph in side_trees:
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

    # شجرة كبيرة وارفة في الوسط/الخلفية لمشهد الصباح والجلوس تحتها
    if morning_mix > 0.02:
        t_alpha = int(clamp(250 * morning_mix, 0, 250))
        big_x = WIDTH * 0.50
        big_base_y = horizon_y + 135
        big_top_y = horizon_y - 265
        sway_big = math.sin(t * 1.4) * 14.0
        big_trunk = (*trunk_col, t_alpha)
        big_leaf = (*leaf_col, t_alpha)
        bright_leaf = (
            int(lerp(42, 82, morning_mix)),
            int(lerp(65, 152, morning_mix)),
            int(lerp(45, 68, morning_mix)),
            t_alpha,
        )

        draw.line(
            [(big_x, big_base_y), (big_x + sway_big * 0.5, (big_base_y + big_top_y) * 0.5), (big_x + sway_big, big_top_y)],
            fill=big_trunk,
            width=28,
        )
        for b_i in range(-3, 4):
            ang = -math.pi * 0.5 + b_i * 0.34 + math.sin(t * 1.7 + b_i) * 0.08
            blen = 165.0
            bx2 = big_x + sway_big + math.cos(ang) * blen
            by2 = big_top_y + 25 + math.sin(ang) * blen
            draw.line([(big_x + sway_big, big_top_y + 20), (bx2, by2)], fill=big_trunk, width=12)
            draw.ellipse([bx2 - 88, by2 - 64, bx2 + 88, by2 + 64], fill=big_leaf)

        draw.ellipse([big_x + sway_big - 230, big_top_y - 140, big_x + sway_big + 230, big_top_y + 70], fill=big_leaf)
        draw.ellipse([big_x + sway_big - 170, big_top_y - 165, big_x + sway_big + 150, big_top_y + 20], fill=bright_leaf)

    # تموج رمال الصحراء
    sand_col = (
        int(lerp(62, 168, morning_mix) + 48 * flash),
        int(lerp(46, 134, morning_mix) + 42 * flash),
        int(lerp(34, 92, morning_mix) + 38 * flash),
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


def build_sky_clouds_lightning_and_rain(t: float, morning_mix: float) -> Tuple[Image.Image, float, float]:
    flash = lightning_intensity(t, morning_mix)
    walk_scroll = t * 55.0 * (1.0 - morning_mix)
    drift_y = math.cos(t * 0.16) * 8.0

    # ألوان السماء: ليل عاصف في البداية ثم يتحول إلى صبح مشرق ناعم
    top_rgb = (
        int(lerp(10, 66, morning_mix) + 95 * flash),
        int(lerp(15, 128, morning_mix) + 108 * flash),
        int(lerp(30, 196, morning_mix) + 135 * flash),
    )
    mid_rgb = (
        int(lerp(24, 138, morning_mix) + 85 * flash),
        int(lerp(32, 178, morning_mix) + 95 * flash),
        int(lerp(52, 214, morning_mix) + 118 * flash),
    )
    hor_rgb = (
        int(lerp(74, 232, morning_mix) + 75 * flash),
        int(lerp(52, 192, morning_mix) + 68 * flash),
        int(lerp(38, 136, morning_mix) + 78 * flash),
    )

    img = Image.new("RGB", (WIDTH, HEIGHT), top_rgb)
    draw = ImageDraw.Draw(img)

    horizon_y = int(HEIGHT * 0.64 + drift_y * 0.35)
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

    # شمس الصباح الناعمة عند التحول للصبح
    if morning_mix > 0.05:
        sun_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        sdraw_sun = ImageDraw.Draw(sun_layer)
        sun_x = WIDTH * 0.78
        sun_y = horizon_y - 260
        s_alpha = int(clamp(220 * morning_mix, 0, 220))
        sdraw_sun.ellipse([sun_x - 140, sun_y - 140, sun_x + 140, sun_y + 140], fill=(255, 235, 175, int(s_alpha * 0.35)))
        sdraw_sun.ellipse([sun_x - 68, sun_y - 68, sun_x + 68, sun_y + 68], fill=(255, 246, 210, s_alpha))
        img = Image.alpha_composite(img.convert("RGBA"), sun_layer.filter(ImageFilter.GaussianBlur(radius=16))).convert("RGB")

    # نجوم تلمع في السماء (تخفت نهاراً مع الصباح)
    star_vis = clamp(1.0 - morning_mix * 1.35, 0.0, 1.0)
    if star_vis > 0.02:
        rng = random.Random(42)
        star_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(star_layer)
        for _ in range(125):
            sx = rng.uniform(25, WIDTH - 25)
            sy = rng.uniform(35, horizon_y - 110)
            rad = rng.uniform(1.3, 3.6)
            phase = rng.uniform(0.0, math.tau)
            twinkle = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t * 3.4 + phase))
            alpha = int(clamp(240 * twinkle * (1.0 - 0.55 * flash) * star_vis, 0, 245))
            if alpha > 5:
                sdraw.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=(255, 248, 225, alpha))
                if rad > 2.6 and twinkle > 0.78:
                    sdraw.line([(sx - rad * 2.2, sy), (sx + rad * 2.2, sy)], fill=(255, 248, 225, int(alpha * 0.55)), width=1)
                    sdraw.line([(sx, sy - rad * 2.2), (sx, sy + rad * 2.2)], fill=(255, 248, 225, int(alpha * 0.55)), width=1)
        img = Image.alpha_composite(img.convert("RGBA"), star_layer).convert("RGB")

    # غيوم متحركة وبرق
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
        c_alpha = int(clamp(lerp(105, 70, morning_mix) + 85 * flash, 55, 195))
        c_rgb = (
            int(lerp(38, 248, morning_mix) + 145 * flash),
            int(lerp(44, 248, morning_mix) + 155 * flash),
            int(lerp(62, 255, morning_mix) + 185 * flash),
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
    img = draw_ancient_civilization_and_trees(img, float(horizon_y), t, flash, morning_mix)

    # كثبان/أرض الصحراء
    dune_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dune_layer)
    near_dune = []
    dune_col = (
        int(lerp(34, 152, morning_mix) + 36 * flash),
        int(lerp(25, 118, morning_mix) + 32 * flash),
        int(lerp(22, 82, morning_mix) + 38 * flash),
        255,
    )
    for x in range(-40, WIDTH + 80, 40):
        wx = x
        wy = horizon_y + 42 + 24 * math.sin((x + walk_scroll) * 0.0045 + 2.1) + drift_y * 0.5
        near_dune.append((wx, wy))
    near_dune.extend([(WIDTH + 80, HEIGHT), (-40, HEIGHT)])
    ddraw.polygon(near_dune, fill=dune_col)
    img = Image.alpha_composite(img.convert("RGBA"), dune_layer.filter(ImageFilter.GaussianBlur(radius=1.5))).convert("RGB")

    # مطر خفيف في فترة المشي فقط ويختفي عند الصباح
    rain_vis = clamp(1.0 - morning_mix * 1.5, 0.0, 1.0)
    if rain_vis > 0.02:
        rain_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        rdraw = ImageDraw.Draw(rain_layer)
        rain_rng = random.Random(77)
        wind_dx = -16.0 + math.sin(t * 1.6) * 5.0
        drop_len = 28.0
        r_alpha = int(clamp(58 * rain_vis, 0, 65))
        for _ in range(95):
            rx_base = rain_rng.uniform(0, WIDTH + 120)
            ry_base = rain_rng.uniform(0, HEIGHT)
            rx = (rx_base + t * (-190.0 + wind_dx * 2.0)) % (WIDTH + 120) - 60
            ry = (ry_base + t * 1350.0) % HEIGHT
            rdraw.line([(rx, ry), (rx + wind_dx * 0.45, ry + drop_len)], fill=(205, 222, 245, r_alpha), width=2)
        img = Image.alpha_composite(img.convert("RGBA"), rain_layer).convert("RGB")

    return img, float(horizon_y), flash


def draw_robed_character(
    canvas: Image.Image,
    cx: float,
    base_y: float,
    scale: float,
    t: float,
    phase_offset: float,
    speaking: float,
    mouth_pulse: float,
    is_walking: bool,
    flash: float = 0.0,
    hand_side: int = 1,
    robe_tint: Tuple[int, int, int] = (116, 76, 42),
    tunic_tint: Tuple[int, int, int] = (222, 210, 188),
    turban_tint: Tuple[int, int, int] = (54, 92, 68),
) -> None:
    if is_walking:
        walk_freq = 4.6
        stride_phase = t * walk_freq + phase_offset
        step_forward_x = math.sin(stride_phase) * (14.0 * scale)
        bob_y = abs(math.sin(stride_phase)) * (8.5 * scale)
        body_sway = math.cos(stride_phase) * (8.5 * scale)
    else:
        # جلسة هادئة تحت الشجرة مع تمايل خفيف وميلان للإنصات أو الكلام
        stride_phase = t * 1.4 + phase_offset
        step_forward_x = math.sin(t * 0.9 + phase_offset) * (3.0 * scale)
        bob_y = math.sin(t * 1.8 + phase_offset) * (2.5 * scale)
        body_sway = math.sin(t * 1.1 + phase_offset) * (4.0 * scale)

    hip_y = base_y - (118 * scale if is_walking else 62 * scale) - bob_y
    hip_x = cx + step_forward_x * 0.45 + body_sway * 0.35

    shoulder_x = cx + step_forward_x * 0.65 + body_sway * 0.85
    shoulder_y = base_y - (312 * scale if is_walking else 238 * scale) - bob_y * 1.1

    head_tilt = math.sin(stride_phase * 0.5 + phase_offset) * 0.045 + math.sin(t * 1.5 + phase_offset) * (0.04 * speaking)
    head_nod = math.sin(stride_phase * 2.0) * (2.2 * scale) + math.sin(t * 3.1 + phase_offset) * (3.5 * scale * speaking)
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

    if is_walking:
        leg_w = max(8, int(22 * scale))
        for leg_idx, side_sign in enumerate((-1.0, 1.0)):
            l_phase = stride_phase + (0.0 if leg_idx == 0 else math.pi)
            stride_x = math.sin(l_phase) * (34.0 * scale)
            foot_lift = max(0.0, math.cos(l_phase)) * (22.0 * scale)

            l_hip_x = hip_x + side_sign * (22 * scale)
            l_hip_y = hip_y
            foot_x = l_hip_x + stride_x
            foot_y = base_y - foot_lift

            knee_x = (l_hip_x + foot_x) * 0.5 + (10.0 * scale if stride_x > 0 else -4.0 * scale)
            knee_y = (l_hip_y + foot_y) * 0.5 - foot_lift * 0.35

            fdraw.line([(l_hip_x, l_hip_y), (knee_x, knee_y), (foot_x, foot_y)], fill=(*tu_col, 245), width=leg_w)
            fdraw.ellipse(
                [foot_x - 14 * scale, foot_y - 7 * scale, foot_x + 22 * scale, foot_y + 9 * scale],
                fill=(72, 46, 30, 245),
            )

        for d_i in range(4):
            dust_x = cx - (25 + d_i * 18) * scale + math.sin(stride_phase * 2.0 + d_i) * (10 * scale)
            dust_y = base_y - (3 + d_i * 4) * scale
            dust_r = (5 + d_i * 2) * scale
            fdraw.ellipse([dust_x - dust_r, dust_y - dust_r * 0.6, dust_x + dust_r, dust_y + dust_r * 0.6], fill=(185, 162, 132, 75))
    else:
        # جلسة متربعة/متكئة على الأرض تحت الشجرة
        sit_w = 136 * scale
        fdraw.ellipse(
            [hip_x - sit_w * 0.6, base_y - 22 * scale, hip_x + sit_w * 0.6, base_y + 12 * scale],
            fill=(*tu_col, 235),
        )

    # الرداء الداخلي
    tunic_top_w = 96 * scale
    tunic_bot_w = 148 * scale if is_walking else 156 * scale
    bot_y_val = (hip_y + 28 * scale) if is_walking else (base_y - 8 * scale)
    tunic_pts = [
        (shoulder_x - tunic_top_w * 0.5, shoulder_y),
        (shoulder_x + tunic_top_w * 0.5, shoulder_y),
        (hip_x + tunic_bot_w * 0.52, bot_y_val),
        (hip_x - tunic_bot_w * 0.52, bot_y_val),
    ]
    fdraw.polygon(tunic_pts, fill=(*tu_col, 248))

    for fold_i in range(-2, 3):
        fx_top = shoulder_x + fold_i * (15 * scale)
        fx_bot = hip_x + fold_i * (22 * scale) + math.sin(stride_phase + fold_i) * (3 * scale)
        fdraw.line(
            [(fx_top, shoulder_y + 18 * scale), (fx_bot, bot_y_val - 6 * scale)],
            fill=(145, 130, 110, 110),
            width=max(2, int(3 * scale)),
        )

    belt_y = shoulder_y + 104 * scale
    belt_half_w = 54 * scale
    fdraw.rectangle(
        [shoulder_x - belt_half_w, belt_y - 9 * scale, shoulder_x + belt_half_w, belt_y + 9 * scale],
        fill=(122, 46, 36, 235),
    )

    # العباءة الخارجية
    cloak_sway = body_sway * 1.15 + math.sin(stride_phase - 0.5) * (7 * scale)
    left_cloak = [
        (shoulder_x - 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x - 106 * scale + cloak_sway * 0.5, shoulder_y + 102 * scale),
        (hip_x - 128 * scale + cloak_sway, bot_y_val - 4 * scale),
        (hip_x - 36 * scale + cloak_sway * 0.4, bot_y_val - 2 * scale),
        (shoulder_x - 24 * scale, shoulder_y + 122 * scale),
    ]
    right_cloak = [
        (shoulder_x + 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x + 106 * scale + cloak_sway * 0.5, shoulder_y + 102 * scale),
        (hip_x + 128 * scale + cloak_sway, bot_y_val - 4 * scale),
        (hip_x + 36 * scale + cloak_sway * 0.4, bot_y_val - 2 * scale),
        (shoulder_x + 24 * scale, shoulder_y + 122 * scale),
    ]
    fdraw.polygon(left_cloak, fill=(*r_col, 248))
    fdraw.polygon(right_cloak, fill=(*r_col, 248))
    fdraw.line([left_cloak[1], left_cloak[2]], fill=(45, 28, 16, 135), width=max(2, int(4 * scale)))
    fdraw.line([right_cloak[1], right_cloak[2]], fill=(45, 28, 16, 135), width=max(2, int(4 * scale)))

    # حركة اليد
    hand_swing = (
        math.sin(stride_phase + math.pi) * (18 * scale if is_walking else 8 * scale)
        + speaking * math.sin(t * 4.5 + phase_offset) * (15 * scale)
    )
    hand_lift = math.cos(t * 1.8 + phase_offset) * (14 * scale) + speaking * (20 * scale)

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

    other_side = -hand_side
    o_sh_x = shoulder_x + other_side * (54 * scale)
    o_sh_y = shoulder_y + 20 * scale
    o_swing = math.sin(stride_phase) * (22 * scale if is_walking else 6 * scale)
    o_el_x = o_sh_x + other_side * (20 * scale) + o_swing * 0.5
    o_el_y = o_sh_y + 66 * scale
    o_hd_x = o_el_x + other_side * (14 * scale) + o_swing
    o_hd_y = o_el_y + 40 * scale
    fdraw.line([(o_sh_x, o_sh_y), (o_el_x, o_el_y), (o_hd_x, o_hd_y)], fill=(*r_col, 240), width=arm_w)
    fdraw.ellipse([o_hd_x - 12 * scale, o_hd_y - 10 * scale, o_hd_x + 12 * scale, o_hd_y + 10 * scale], fill=(224, 196, 162, 230))

    # وشاح العنق والعمة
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

    # الوجه المضيء ونبض الحلك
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


def render_frame(
    frame_idx: int,
    timed_segments: List[Tuple[str, float, float]],
    total_duration: float,
) -> Image.Image:
    t = frame_idx / FPS
    speaking, mouth_pulse = speech_activity_and_mouth_pulse(t, timed_segments)
    _, morning_mix = scene_mode_at(t, total_duration)

    frame, horizon_y, flash = build_sky_clouds_lightning_and_rain(t, morning_mix)
    ground_y = horizon_y + 215

    # 1. مرحلة المشي في البداية
    if morning_mix < 0.55:
        is_walk = True
        draw_robed_character(
            canvas=frame,
            cx=WIDTH * 0.37,
            base_y=ground_y,
            scale=1.05,
            t=t,
            phase_offset=0.0,
            speaking=speaking,
            mouth_pulse=mouth_pulse,
            is_walking=is_walk,
            flash=flash,
            hand_side=1,
            robe_tint=(116, 76, 42),
            tunic_tint=(222, 210, 188),
            turban_tint=(54, 92, 68),
        )
        draw_robed_character(
            canvas=frame,
            cx=WIDTH * 0.67,
            base_y=ground_y + 18,
            scale=0.92,
            t=t,
            phase_offset=1.6,
            speaking=speaking * 0.55,
            mouth_pulse=mouth_pulse * 0.55,
            is_walking=is_walk,
            flash=flash,
            hand_side=-1,
            robe_tint=(84, 66, 92),
            tunic_tint=(205, 196, 178),
            turban_tint=(68, 82, 102),
        )

    # 2. مرحلة الصباح والجلوس تحت الشجرة مع التفاف حوالي 10 صحابة حوله
    if morning_mix >= 0.45:
        # صف خلفي من الصحابة (5 صحابة) يلتفون حول الجلسة تحت الشجرة
        back_companions = [
            (WIDTH * 0.14, ground_y - 12, 0.72, 0.3, (96, 72, 54), (210, 198, 176), (62, 88, 72)),
            (WIDTH * 0.30, ground_y - 18, 0.75, 1.1, (76, 86, 102), (214, 204, 184), (92, 74, 52)),
            (WIDTH * 0.50, ground_y - 22, 0.78, 1.9, (112, 82, 48), (220, 210, 190), (54, 92, 68)),
            (WIDTH * 0.70, ground_y - 18, 0.75, 2.7, (84, 66, 92), (206, 196, 178), (74, 86, 104)),
            (WIDTH * 0.86, ground_y - 12, 0.72, 3.5, (104, 70, 44), (212, 202, 182), (86, 66, 48)),
        ]
        for idx_c, (cx_p, by_p, sc_p, ph_p, rb_c, tn_c, tb_c) in enumerate(back_companions):
            draw_robed_character(
                canvas=frame,
                cx=cx_p,
                base_y=by_p,
                scale=sc_p,
                t=t,
                phase_offset=ph_p,
                speaking=0.0,
                mouth_pulse=0.0,
                is_walking=False,
                flash=0.0,
                hand_side=1 if idx_c % 2 == 0 else -1,
                robe_tint=rb_c,
                tunic_tint=tn_c,
                turban_tint=tb_c,
            )

        # الشخصية الرئيسية المتكلمة في الوسط تحت الشجرة
        draw_robed_character(
            canvas=frame,
            cx=WIDTH * 0.44,
            base_y=ground_y + 12,
            scale=0.95,
            t=t,
            phase_offset=0.0,
            speaking=speaking,
            mouth_pulse=mouth_pulse,
            is_walking=False,
            flash=0.0,
            hand_side=1,
            robe_tint=(116, 76, 42),
            tunic_tint=(222, 210, 188),
            turban_tint=(54, 92, 68),
        )

        # صف أمامي وجانبي من الصحابة (5 صحابة إضافيين ليصبح العدد حوالي 10 صحابة ملتمين عليه)
        front_companions = [
            (WIDTH * 0.12, ground_y + 34, 0.82, 0.6, (72, 82, 96), (212, 202, 184), (96, 72, 48)),
            (WIDTH * 0.27, ground_y + 42, 0.84, 1.4, (108, 74, 46), (218, 208, 188), (64, 88, 74)),
            (WIDTH * 0.63, ground_y + 24, 0.86, 2.2, (84, 66, 92), (205, 196, 178), (68, 82, 102)),
            (WIDTH * 0.78, ground_y + 40, 0.83, 3.0, (94, 78, 52), (214, 204, 184), (58, 90, 68)),
            (WIDTH * 0.91, ground_y + 32, 0.80, 3.8, (78, 68, 88), (208, 198, 180), (88, 70, 50)),
        ]
        for idx_f, (cx_f, by_f, sc_f, ph_f, rb_f, tn_f, tb_f) in enumerate(front_companions):
            draw_robed_character(
                canvas=frame,
                cx=cx_f,
                base_y=by_f,
                scale=sc_f,
                t=t,
                phase_offset=ph_f,
                speaking=0.0,
                mouth_pulse=0.0,
                is_walking=False,
                flash=0.0,
                hand_side=-1 if idx_f % 2 == 0 else 1,
                robe_tint=rb_f,
                tunic_tint=tn_f,
                turban_tint=tb_f,
            )

    return frame


def render_chunk_video(
    start_frame: int,
    end_frame: int,
    timed_segments: List[Tuple[str, float, float]],
    total_duration: float,
    out_chunk_mp4: str,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        for local_i, frame_idx in enumerate(range(start_frame, end_frame)):
            img = render_frame(frame_idx, timed_segments, total_duration)
            img.save(os.path.join(tmpdir, f"frame_{local_i:05d}.png"), format="PNG")

        cmd = [
            "ffmpeg",
            "-y",
            "-framerate",
            str(FPS),
            "-i",
            os.path.join(tmpdir, "frame_%05d.png"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "veryfast",
            "-crf",
            "22",
            out_chunk_mp4,
        ]
        subprocess.run(cmd, check=True)


def main() -> None:
    out_video = "output_short.mp4"
    mixed_mp3 = "mixed_audio.mp3"

    timed_segments, total_duration = asyncio.run(synthesize_narration_and_mix(STORY_SEGMENTS, mixed_mp3))
    total_frames = int(math.ceil(total_duration * FPS))
    frames_per_chunk = int(CHUNK_SECONDS * FPS)

    with tempfile.TemporaryDirectory() as workdir:
        chunk_files: List[str] = []
        chunk_idx = 0
        for start_f in range(0, total_frames, frames_per_chunk):
            end_f = min(total_frames, start_f + frames_per_chunk)
            chunk_path = os.path.join(workdir, f"chunk_{chunk_idx:03d}.mp4")
            render_chunk_video(start_f, end_f, timed_segments, total_duration, chunk_path)
            chunk_files.append(chunk_path)
            chunk_idx += 1

        merged_video = os.path.join(workdir, "merged_video.mp4")
        concat_list = os.path.join(workdir, "chunks.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for cf in chunk_files:
                f.write(f"file '{cf}'\n")

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                concat_list,
                "-c",
                "copy",
                merged_video,
            ],
            check=True,
        )

        final_cmd = ["ffmpeg", "-y", "-i", merged_video]
        if os.path.exists(mixed_mp3) and os.path.getsize(mixed_mp3) > 0:
            final_cmd.extend(["-i", mixed_mp3, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest"])
        else:
            final_cmd.extend(["-c", "copy"])
        final_cmd.append(out_video)
        subprocess.run(final_cmd, check=True)

    if os.path.exists(mixed_mp3):
        try:
            os.remove(mixed_mp3)
        except OSError:
            pass


if __name__ == "__main__":
    main()
