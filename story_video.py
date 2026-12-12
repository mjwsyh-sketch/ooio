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
        "في ليالي الصحراء الهادئة، حيث تتلألأ النجوم فوق الكثبان، كانت الحكمة تنير دروب الباحثين عن الحق.",
        4.5,
    ),
    (
        "بصوت يملؤه السكينة والوقار، كان يروي معاني الصبر واليقين لمن حوله تحت ضوء القمر.",
        4.5,
    ),
    (
        "ومع كل كلمة صادقة، كانت السكينة تمتد في الأفق، وتبقى أثر النور حاضراً في القلوب.",
        4.0,
    ),
]


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


async def synthesize_narration(segments: List[Tuple[str, float]], out_mp3: str) -> List[Tuple[str, float, float]]:
    """
    يولد مقاطع الصوت لكل فقرة ويحسب مدة كل مقطع بدقة.
    إذا تعذر الاتصال بالشبكة أثناء الاختبار، يعود تلقائياً إلى المدة التقديرية.
    """
    timed_segments: List[Tuple[str, float, float]] = []
    current_t = 0.0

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
            current_t += duration + 0.35  # وقفة صمت طبيعية بين الفقرات

        if part_files and shutil.which("ffmpeg"):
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
                    out_mp3,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )

    return timed_segments


def speech_activity_and_mouth_pulse(t: float, timed_segments: List[Tuple[str, float, float]]) -> Tuple[float, float]:
    """
    يحسب شدة الكلام الحالية (0..1) ونبض حركة الحلك / الفم المتزامن مع المقاطع الصوتية.
    يهدأ أثناء فترات الصمت (Pause Resonance).
    """
    speaking = 0.0
    local_t = 0.0
    for _, start_t, end_t in timed_segments:
        if start_t <= t <= end_t:
            seg_len = max(0.1, end_t - start_t)
            prog = (t - start_t) / seg_len
            # تخفيف في البداية والنهاية لتبدو الحركة طبيعية
            envelope = math.sin(math.pi * clamp(prog, 0.0, 1.0)) ** 0.35
            speaking = clamp(0.65 + 0.35 * envelope, 0.0, 1.0)
            local_t = t - start_t
            break

    # ترددات مركبة لمحاكاة إيقاع الكلام وحركة الحلك
    syllable_wave = 0.5 + 0.5 * math.sin(local_t * 13.5)
    cadence_wave = 0.5 + 0.5 * math.sin(local_t * 5.2 + 0.8)
    mouth_pulse = speaking * (0.35 + 0.65 * (syllable_wave * 0.7 + cadence_wave * 0.3))
    return speaking, clamp(mouth_pulse, 0.0, 1.0)


def build_sky_and_desert_backdrop(t: float) -> Image.Image:
    """
    يرسم سماء ليلية متدرجة، نجوماً متلألئة، قمراً هادئاً، وتلالاً صحراوية منحنية ناعمة (Living Horizon).
    """
    drift_x = math.sin(t * 0.25) * 18.0
    drift_y = math.cos(t * 0.18) * 10.0

    # تدرج لوني ليلي عميق (أزرق كحلي وبني داكن دافئ عند الأفق)
    top_rgb = (10, 16, 32)
    mid_rgb = (24, 34, 58)
    hor_rgb = (78, 52, 38)

    img = Image.new("RGB", (WIDTH, HEIGHT), top_rgb)
    draw = ImageDraw.Draw(img)

    horizon_y = int(HEIGHT * 0.66 + drift_y * 0.35)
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

    # نجوم ثابتة التوزيع مع وميض ناعم
    rng = random.Random(42)
    star_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(star_layer)
    for i in range(110):
        sx = rng.uniform(30, WIDTH - 30) + drift_x * 0.2
        sy = rng.uniform(40, horizon_y - 90)
        rad = rng.uniform(1.2, 3.2)
        phase = rng.uniform(0.0, math.tau)
        twinkle = 0.55 + 0.45 * math.sin(t * 2.1 + phase)
        alpha = int(235 * twinkle)
        sdraw.ellipse([sx - rad, sy - rad, sx + rad, sy + rad], fill=(255, 246, 220, alpha))

    # قمر ناعم في الأعلى جهة اليمين
    moon_x = WIDTH * 0.76 + drift_x * 0.35
    moon_y = HEIGHT * 0.19 + drift_y * 0.4
    moon_r = 58
    moon_glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    mgdraw = ImageDraw.Draw(moon_glow)
    mgdraw.ellipse([moon_x - moon_r * 2.6, moon_y - moon_r * 2.6, moon_x + moon_r * 2.6, moon_y + moon_r * 2.6], fill=(235, 242, 255, 36))
    mgdraw.ellipse([moon_x - moon_r * 1.6, moon_y - moon_r * 1.6, moon_x + moon_r * 1.6, moon_y + moon_r * 1.6], fill=(245, 248, 255, 65))
    moon_glow = moon_glow.filter(ImageFilter.GaussianBlur(radius=28))
    img = Image.alpha_composite(img.convert("RGBA"), moon_glow)

    sdraw.ellipse([moon_x - moon_r, moon_y - moon_r, moon_x + moon_r, moon_y + moon_r], fill=(250, 252, 255, 235))
    img = Image.alpha_composite(img, star_layer.filter(ImageFilter.GaussianBlur(radius=0.6)))

    # كثبان وتلال صحراوية بمنحنيات ناعمة (بدون حواف حادة)
    dune_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dune_layer)

    far_hill = []
    for x in range(-40, WIDTH + 80, 40):
        wx = x + drift_x * 0.6
        wy = horizon_y - 28 - 22 * math.sin(x * 0.0042 + 0.6) - 10 * math.cos(x * 0.009)
        far_hill.append((wx, wy))
    far_hill.extend([(WIDTH + 80, HEIGHT), (-40, HEIGHT)])
    ddraw.polygon(far_hill, fill=(36, 29, 34, 245))

    near_dune = []
    for x in range(-40, WIDTH + 80, 40):
        wx = x + drift_x
        wy = horizon_y + 38 + 26 * math.sin(x * 0.0035 + 2.1) + drift_y * 0.5
        near_dune.append((wx, wy))
    near_dune.extend([(WIDTH + 80, HEIGHT), (-40, HEIGHT)])
    ddraw.polygon(near_dune, fill=(22, 18, 24, 255))

    img = Image.alpha_composite(img, dune_layer.filter(ImageFilter.GaussianBlur(radius=1.5)))
    return img.convert("RGB")


def draw_robed_figure(
    canvas: Image.Image,
    cx: float,
    base_y: float,
    scale: float,
    t: float,
    phase_offset: float,
    speaking: float,
    mouth_pulse: float,
    hand_side: int = 1,
    robe_tint: Tuple[int, int, int] = (112, 74, 42),
    tunic_tint: Tuple[int, int, int] = (218, 206, 184),
    turban_tint: Tuple[int, int, int] = (54, 88, 66),
) -> None:
    """
    يرسم شخصية بعباءة ورداء وعمامة بمنحنيات ناعمة ووهج وجه مضيء،
    مع حركة متناسقة لـ: الجسم، الرأس، اليد، والحلك (نبض الكلام).
    """
    # 1. حركة الجسم: تمايل وتنفس ناعم بمنحنيات انسيابية
    body_sway = math.sin(t * 1.15 + phase_offset) * (10.0 * scale)
    breath = math.sin(t * 2.0 + phase_offset) * (3.0 * scale)

    shoulder_x = cx + body_sway * 0.65
    shoulder_y = base_y - 310 * scale + breath

    # 2. حركة الرأس: إمالة والتفات هادئ يتبع إيقاع الكلام
    head_tilt = math.sin(t * 1.45 + phase_offset * 1.3) * (0.06 + 0.04 * speaking)
    head_nod = math.sin(t * 3.1 + phase_offset) * (4.0 * scale * speaking)
    head_x = shoulder_x + math.sin(head_tilt) * (42.0 * scale)
    head_y = shoulder_y - 72.0 * scale + head_nod

    fig_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fig_layer)

    # الرداء الداخلي الطويل بانحناء ناعم
    tunic_top_w = 96 * scale
    tunic_bot_w = 156 * scale
    tunic_pts = [
        (shoulder_x - tunic_top_w * 0.5, shoulder_y),
        (shoulder_x + tunic_top_w * 0.5, shoulder_y),
        (cx + body_sway * 0.25 + tunic_bot_w * 0.55, base_y),
        (cx + body_sway * 0.25 - tunic_bot_w * 0.55, base_y),
    ]
    fdraw.polygon(tunic_pts, fill=(*tunic_tint, 245))

    # ثنيات ناعمة على الرداء
    for fold_i in range(-2, 3):
        fx_top = shoulder_x + fold_i * (15 * scale)
        fx_bot = cx + body_sway * 0.25 + fold_i * (26 * scale) + math.sin(t * 1.5 + fold_i) * (4 * scale)
        fdraw.line([(fx_top, shoulder_y + 18 * scale), (fx_bot, base_y - 8 * scale)], fill=(155, 142, 122, 95), width=max(2, int(3 * scale)))

    # العباءة الخارجية المنحنية (بدون زوايا هندسية حادة)
    cloak_sway = body_sway * 1.15 + math.sin(t * 1.7 + phase_offset) * (7 * scale)
    left_cloak = [
        (shoulder_x - 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x - 108 * scale + cloak_sway * 0.5, shoulder_y + 115 * scale),
        (cx - 148 * scale + cloak_sway, base_y - 4 * scale),
        (cx - 42 * scale + cloak_sway * 0.4, base_y - 2 * scale),
        (shoulder_x - 24 * scale, shoulder_y + 135 * scale),
    ]
    right_cloak = [
        (shoulder_x + 52 * scale, shoulder_y - 6 * scale),
        (shoulder_x + 108 * scale + cloak_sway * 0.5, shoulder_y + 115 * scale),
        (cx + 148 * scale + cloak_sway, base_y - 4 * scale),
        (cx + 42 * scale + cloak_sway * 0.4, base_y - 2 * scale),
        (shoulder_x + 24 * scale, shoulder_y + 135 * scale),
    ]
    fdraw.polygon(left_cloak, fill=(*robe_tint, 245))
    fdraw.polygon(right_cloak, fill=(*robe_tint, 245))

    # 3. حركة اليد: ذراع تتحرك بإيماءة هادئة ومتوازنة مع الكلام
    hand_swing = math.sin(t * 2.2 + phase_offset) * (24 * scale) + speaking * math.sin(t * 4.5 + phase_offset) * (16 * scale)
    hand_lift = math.cos(t * 1.8 + phase_offset) * (18 * scale) + speaking * (22 * scale)

    # اليد النشطة (ترتفع وتتحرك بإيماءة دعاء/إلقاء هادئ)
    active_sh_x = shoulder_x + hand_side * (56 * scale)
    active_sh_y = shoulder_y + 18 * scale
    elbow_x = active_sh_x + hand_side * (36 * scale) + hand_swing * 0.4
    elbow_y = active_sh_y + 52 * scale - hand_lift * 0.45
    hand_x = elbow_x + hand_side * (26 * scale) + hand_swing * 0.8
    hand_y = elbow_y - 38 * scale - hand_lift * 0.75

    arm_w = max(8, int(24 * scale))
    fdraw.line([(active_sh_x, active_sh_y), (elbow_x, elbow_y), (hand_x, hand_y)], fill=(*robe_tint, 240), width=arm_w)
    # كف اليد والأصابع بنعومة
    palm_r = 14 * scale
    fdraw.ellipse([hand_x - palm_r, hand_y - palm_r * 0.8, hand_x + palm_r, hand_y + palm_r * 0.8], fill=(224, 196, 162, 235))
    for f_idx in range(-1, 3):
        fx = hand_x + hand_side * (8 * scale) + f_idx * (4 * scale)
        fy = hand_y - (10 + f_idx * 2) * scale
        fdraw.line([(hand_x + hand_side * (4 * scale), hand_y - 4 * scale), (fx, fy)], fill=(224, 196, 162, 230), width=max(3, int(5 * scale)))

    # اليد الثانية الهادئة
    other_side = -hand_side
    o_sh_x = shoulder_x + other_side * (54 * scale)
    o_sh_y = shoulder_y + 20 * scale
    o_el_x = o_sh_x + other_side * (24 * scale) + body_sway * 0.3
    o_el_y = o_sh_y + 68 * scale
    o_hd_x = o_el_x + other_side * (18 * scale)
    o_hd_y = o_el_y + 42 * scale + math.sin(t * 1.5 + phase_offset) * (6 * scale)
    fdraw.line([(o_sh_x, o_sh_y), (o_el_x, o_el_y), (o_hd_x, o_hd_y)], fill=(*robe_tint, 235), width=arm_w)
    fdraw.ellipse([o_hd_x - 12 * scale, o_hd_y - 10 * scale, o_hd_x + 12 * scale, o_hd_y + 10 * scale], fill=(224, 196, 162, 225))

    # وشاح العنق والعمامة حول الرأس
    scarf_y = shoulder_y + 4 * scale
    fdraw.ellipse([shoulder_x - 54 * scale, scarf_y - 16 * scale, shoulder_x + 54 * scale, scarf_y + 20 * scale], fill=(*turban_tint, 235))

    # تنعيم طفيف لجسم الشخصية قبل إضافة وهج الوجه
    fig_layer = fig_layer.filter(ImageFilter.GaussianBlur(radius=1.2))

    # 4. الوجه المضيء وحركة الحلك (نبض منطقة الكلام المتزامن مع الصوت)
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)

    # هالة ضوئية كبيرة ناعمة بدون حواف دائرية حادة
    halo_r = (95 + 18 * speaking + 14 * mouth_pulse) * scale
    gdraw.ellipse([head_x - halo_r * 1.7, head_y - halo_r * 1.7, head_x + halo_r * 1.7, head_y + halo_r * 1.7], fill=(255, 214, 130, 58))
    gdraw.ellipse([head_x - halo_r * 1.15, head_y - halo_r * 1.15, head_x + halo_r * 1.15, head_y + halo_r * 1.15], fill=(255, 236, 180, 115))

    # نور الوجه نفسه
    face_r = 34 * scale
    gdraw.ellipse([head_x - face_r, head_y - face_r * 1.1, head_x + face_r, head_y + face_r * 1.15], fill=(255, 250, 230, 220))

    # نبض الحلك (منطقة الفم/الكلام) يزداد ويتسع بخفة مع نبض الكلام
    mouth_y = head_y + 14 * scale + mouth_pulse * (3.5 * scale)
    mouth_rx = (9.0 + 7.5 * mouth_pulse) * scale
    mouth_ry = (4.5 + 8.5 * mouth_pulse) * scale
    if mouth_pulse > 0.08:
        mouth_alpha = int(clamp(90 + 150 * mouth_pulse, 0, 245))
        gdraw.ellipse([head_x - mouth_rx, mouth_y - mouth_ry, head_x + mouth_rx, mouth_y + mouth_ry], fill=(255, 255, 245, mouth_alpha))

    # العمة فوق الرأس
    turban_y = head_y - 24 * scale
    gdraw.ellipse([head_x - 42 * scale, turban_y - 24 * scale, head_x + 42 * scale, turban_y + 16 * scale], fill=(*turban_tint, 235))

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=22 * scale))

    composed = Image.alpha_composite(canvas.convert("RGBA"), fig_layer)
    composed = Image.alpha_composite(composed, glow_layer)
    canvas.paste(composed.convert("RGB"), (0, 0))


def render_frame(frame_idx: int, total_frames: int, timed_segments: List[Tuple[str, float, float]]) -> Image.Image:
    t = frame_idx / FPS
    speaking, mouth_pulse = speech_activity_and_mouth_pulse(t, timed_segments)

    frame = build_sky_and_desert_backdrop(t)

    # شخصيتان متناسقتان في المشهد بأسلوب قريب من الصور المرجعية
    ground_y = HEIGHT * 0.78
    draw_robed_figure(
        canvas=frame,
        cx=WIDTH * 0.37,
        base_y=ground_y,
        scale=1.05,
        t=t,
        phase_offset=0.0,
        speaking=speaking,
        mouth_pulse=mouth_pulse,
        hand_side=1,
        robe_tint=(116, 76, 42),
        tunic_tint=(222, 210, 188),
        turban_tint=(52, 86, 65),
    )
    draw_robed_figure(
        canvas=frame,
        cx=WIDTH * 0.67,
        base_y=ground_y + 18,
        scale=0.92,
        t=t,
        phase_offset=1.6,
        speaking=speaking * 0.55,
        mouth_pulse=mouth_pulse * 0.55,
        hand_side=-1,
        robe_tint=(84, 66, 92),
        tunic_tint=(205, 196, 178),
        turban_tint=(68, 78, 96),
    )

    return frame


def main() -> None:
    out_video = "output_short.mp4"
    narration_mp3 = "narration.mp3"

    timed_segments = asyncio.run(synthesize_narration(STORY_SEGMENTS, narration_mp3))
    total_duration = max(10.0, timed_segments[-1][2] + 0.8 if timed_segments else 12.0)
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
        if os.path.exists(narration_mp3) and os.path.getsize(narration_mp3) > 0:
            cmd.extend(["-i", narration_mp3])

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
        if os.path.exists(narration_mp3) and os.path.getsize(narration_mp3) > 0:
            cmd.extend(["-c:a", "aac", "-b:a", "128k", "-shortest"])

        cmd.append(out_video)
        subprocess.run(cmd, check=True)

    if os.path.exists(narration_mp3):
        try:
            os.remove(narration_mp3)
        except OSError:
            pass


if __name__ == "__main__":
    main()
