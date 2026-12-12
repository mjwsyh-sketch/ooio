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
LOGO_PATH = "logo.png"

STORY_SEGMENTS = [
    (
        "في الأيام الأخيرة من حياة النبي محمد صلى الله عليه وآله في المدينة المنورة، اشتد به وجع المرض في يوم الخميس.",
        11.5,
    ),
    (
        "طلب النبي ممن حضر عنده صحيفة ودواة ليكتب لهم كتاباً، وقال إنه كتاب لن يضلوا بعده أبداً.",
        11.5,
    ),
    (
        "تباينت آراء الحاضرين، فبعضهم دعا إلى إحضار ما طلب، وبعضهم رأى أن كتاب الله كافٍ وأن الوجع قد اشتد به.",
        12.0,
    ),
    (
        "علا الخلاف وكثر اللغط في حضرة النبي، وهو المقام الذي يقتضي السكينة والوقار والالتفاف حول أمره.",
        11.5,
    ),
    (
        "فقال النبي صلى الله عليه وآله: قوموا عني ولا ينبغي عندي التنازع، ثم قال: دعوني فالذي أنا فيه خير.",
        12.0,
    ),
    (
        "لم يُكتب ذلك الكتاب الذي همّ به، وبقيت الحسرة في نفوس من رأوا أن في كتابته حسم كل خلاف.",
        11.5,
    ),
    (
        "كان عبد الله بن عباس إذا ذكر الحادثة يقول: يوم الخميس وما يوم الخميس، وتفيض عيناه بالدمع أسفاً على ما وقع.",
        12.0,
    ),
    (
        "ومع ذلك، بقي النبي حريصاً على نصح أمته وتوجيهها فيما تبقى من كلماته ووصاياه الجامعة.",
        11.0,
    ),
    (
        "من تلك الوصايا المروية: إخراج المشركين من جزيرة العرب، وإكرام الوفود وحسن وفادتهم كما كان يفعل.",
        11.5,
    ),
    (
        "تبقى حادثة يوم الخميس درساً بليغاً في خطورة الاختلاف واللغط عند اللحظات الحاسمة، وفي لزوم الأدب والسكينة.",
        12.0,
    ),
]


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def rgba_int(r: float, g: float, b: float, a: float) -> Tuple[int, int, int, int]:
    return (
        int(clamp(r, 0.0, 255.0)),
        int(clamp(g, 0.0, 255.0)),
        int(clamp(b, 0.0, 255.0)),
        int(clamp(a, 0.0, 255.0)),
    )


def build_ambient_audio(duration: float, out_amb_mp3: str) -> bool:
    if not shutil.which("ffmpeg"):
        return False

    dur_str = f"{max(6.0, duration):.2f}"
    filter_complex = (
        f"anoisesrc=color=brown:amplitude=0.14:duration={dur_str},lowpass=f=190,volume=0.45[breeze];"
        f"anoisesrc=color=pink:amplitude=0.05:duration={dur_str},highpass=f=600,lowpass=f=2600,volume=0.18[room];"
        f"[breeze][room]amix=inputs=2:duration=first:dropout_transition=2,volume=0.75[amb]"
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
            current_t += duration + 0.35

        total_dur = max(45.0, current_t + 0.8)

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
                        "[0:a]volume=1.35[v];[1:a]volume=0.45[a];[v][a]amix=inputs=2:duration=longest:dropout_transition=2[out]",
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


def build_tent_environment(t: float) -> Tuple[Image.Image, float]:
    sway = math.sin(t * 0.85) * 6.0
    top_rgb = (24, 21, 26)
    mid_rgb = (58, 43, 33)
    floor_rgb = (94, 71, 50)

    img = Image.new("RGB", (WIDTH, HEIGHT), top_rgb)
    draw = ImageDraw.Draw(img)

    horizon_y = int(HEIGHT * 0.58)
    for y in range(0, HEIGHT, 6):
        if y < horizon_y:
            k = clamp(y / max(1, horizon_y), 0.0, 1.0)
            r = int(lerp(top_rgb[0], mid_rgb[0], k))
            g = int(lerp(top_rgb[1], mid_rgb[1], k))
            b = int(lerp(top_rgb[2], mid_rgb[2], k))
        else:
            k = clamp((y - horizon_y) / max(1, HEIGHT - horizon_y), 0.0, 1.0)
            r = int(lerp(mid_rgb[0], floor_rgb[0], k))
            g = int(lerp(mid_rgb[1], floor_rgb[1], k))
            b = int(lerp(mid_rgb[2], floor_rgb[2], k))
        draw.rectangle([0, y, WIDTH, y + 6], fill=(r, g, b))

    tent_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    tdraw = ImageDraw.Draw(tent_layer)

    apex_x = WIDTH * 0.50 + sway
    apex_y = 290.0
    left_outer_x = 35.0
    right_outer_x = WIDTH - 35.0
    eave_y = 770.0
    base_y = 1480.0

    # ظل الخيمة الخارجي والعمق
    tdraw.polygon(
        [(apex_x, apex_y - 18), (left_outer_x - 15, eave_y + 15), (right_outer_x + 15, eave_y + 15)],
        fill=rgba_int(28, 21, 17, 235),
    )

    # سقف الخيمة الرئيسي (نسيج داكن مائل للرملي/البني الداكن)
    roof_pts = [
        (apex_x, apex_y),
        (left_outer_x, eave_y),
        (WIDTH * 0.24, eave_y + 38),
        (WIDTH * 0.76, eave_y + 38),
        (right_outer_x, eave_y),
    ]
    tdraw.polygon(roof_pts, fill=rgba_int(66, 48, 36, 248))

    # خطوط ثنايا القماش والأعمدة الداعمة
    for i in range(-4, 5):
        target_x = WIDTH * 0.50 + i * 115.0 + sway * 0.4
        tdraw.line(
            [(apex_x, apex_y + 8), (target_x, eave_y + 20)],
            fill=rgba_int(42, 30, 22, 145),
            width=5,
        )

    # جانبا الخيمة المفتوحة من الوسط لاستقبال الداخل
    left_wall = [
        (left_outer_x, eave_y),
        (255, eave_y + 35),
        (230, base_y),
        (55, base_y),
    ]
    right_wall = [
        (right_outer_x, eave_y),
        (WIDTH - 255, eave_y + 35),
        (WIDTH - 230, base_y),
        (WIDTH - 55, base_y),
    ]
    tdraw.polygon(left_wall, fill=rgba_int(54, 39, 29, 245))
    tdraw.polygon(right_wall, fill=rgba_int(54, 39, 29, 245))

    # إضاءة داخلية دافئة تتمركز حول موضع النبي ﷺ داخل الخيمة
    lamp_flicker = 1.0 + 0.05 * math.sin(t * 4.2) + 0.03 * math.cos(t * 7.1)
    lamp_x = WIDTH * 0.50 + sway * 0.25
    lamp_y = 665.0
    tdraw.ellipse(
        [lamp_x - 360 * lamp_flicker, lamp_y - 260 * lamp_flicker, lamp_x + 360 * lamp_flicker, lamp_y + 340 * lamp_flicker],
        fill=rgba_int(235, 185, 112, 56),
    )
    tdraw.ellipse(
        [lamp_x - 190 * lamp_flicker, lamp_y - 150 * lamp_flicker, lamp_x + 190 * lamp_flicker, lamp_y + 210 * lamp_flicker],
        fill=rgba_int(255, 218, 152, 72),
    )

    # بساط أرضي داخل الخيمة
    rug_pts = [
        (330, 1110),
        (WIDTH - 330, 1110),
        (WIDTH - 135, 1520),
        (135, 1520),
    ]
    tdraw.polygon(rug_pts, fill=rgba_int(112, 56, 42, 165))
    tdraw.polygon(
        [(365, 1135), (WIDTH - 365, 1135), (WIDTH - 180, 1495), (180, 1495)],
        fill=rgba_int(142, 98, 56, 110),
    )

    # حبال تثبيت الخيمة
    tdraw.line([(left_outer_x + 10, eave_y), (18, 1360)], fill=rgba_int(155, 132, 102, 135), width=4)
    tdraw.line([(right_outer_x - 10, eave_y), (WIDTH - 18, 1360)], fill=rgba_int(155, 132, 102, 135), width=4)

    img = Image.alpha_composite(img.convert("RGBA"), tent_layer.filter(ImageFilter.GaussianBlur(radius=3.0))).convert("RGB")

    # ذرات غبار خفيفة أو نور ناعم داخل الخيمة
    dust_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    ddraw = ImageDraw.Draw(dust_layer)
    rng = random.Random(2026)
    for _ in range(36):
        dx = rng.uniform(220, WIDTH - 220) + math.sin(t * 0.9 + rng.uniform(0, 6.28)) * 12.0
        dy = rng.uniform(430, 1380) + math.cos(t * 0.7 + rng.uniform(0, 6.28)) * 10.0
        dr = rng.uniform(2.0, 5.0)
        ddraw.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=rgba_int(255, 226, 175, 42))

    img = Image.alpha_composite(img.convert("RGBA"), dust_layer.filter(ImageFilter.GaussianBlur(radius=1.5))).convert("RGB")
    return img, float(horizon_y)


def draw_seated_figure(
    canvas: Image.Image,
    cx: float,
    base_y: float,
    scale: float,
    t: float,
    phase_offset: float,
    speaking: float,
    mouth_pulse: float,
    is_prophet: bool = False,
    hand_side: int = 1,
    robe_tint: Tuple[int, int, int] = (116, 76, 42),
    tunic_tint: Tuple[int, int, int] = (222, 210, 188),
    turban_tint: Tuple[int, int, int] = (54, 92, 68),
) -> None:
    breath = math.sin(t * 1.6 + phase_offset)
    body_sway = breath * (3.5 * scale) + speaking * math.sin(t * 2.8 + phase_offset) * (3.0 * scale)
    bob_y = breath * (2.0 * scale)

    hip_y = base_y - 54 * scale - bob_y
    hip_x = cx + body_sway * 0.35

    shoulder_x = cx + body_sway * 0.85
    shoulder_y = base_y - 216 * scale - bob_y * 1.1

    head_tilt = math.sin(t * 1.2 + phase_offset) * 0.04 + speaking * math.sin(t * 2.4 + phase_offset) * 0.045
    head_nod = math.sin(t * 2.9 + phase_offset) * (3.2 * scale * speaking)
    head_x = shoulder_x + math.sin(head_tilt) * (36.0 * scale)
    head_y = shoulder_y - 68.0 * scale + head_nod

    r_col = rgba_int(robe_tint[0], robe_tint[1], robe_tint[2], 246)
    tu_col = rgba_int(tunic_tint[0], tunic_tint[1], tunic_tint[2], 246)
    tb_col = rgba_int(turban_tint[0], turban_tint[1], turban_tint[2], 248)

    fig_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    fdraw = ImageDraw.Draw(fig_layer)

    # ظل الجلوس على الأرض/البساط
    fdraw.ellipse(
        [cx - 86 * scale, base_y - 16 * scale, cx + 86 * scale, base_y + 18 * scale],
        fill=rgba_int(26, 17, 11, 88),
    )

    # الجلسة الأرضية للثوب والرداء
    sit_w = 158 * scale
    fdraw.ellipse(
        [hip_x - sit_w * 0.62, base_y - 28 * scale, hip_x + sit_w * 0.62, base_y + 10 * scale],
        fill=rgba_int(tu_col[0], tu_col[1], tu_col[2], 238),
    )

    # الجذع والثوب
    tunic_top_w = 94 * scale
    tunic_bot_w = 154 * scale
    bot_y_val = base_y - 8 * scale
    tunic_pts = [
        (shoulder_x - tunic_top_w * 0.5, shoulder_y),
        (shoulder_x + tunic_top_w * 0.5, shoulder_y),
        (hip_x + tunic_bot_w * 0.52, bot_y_val),
        (hip_x - tunic_bot_w * 0.52, bot_y_val),
    ]
    fdraw.polygon(tunic_pts, fill=tu_col)

    for fold_i in range(-2, 3):
        fx_top = shoulder_x + fold_i * (14 * scale)
        fx_bot = hip_x + fold_i * (21 * scale)
        fdraw.line(
            [(fx_top, shoulder_y + 16 * scale), (fx_bot, bot_y_val - 6 * scale)],
            fill=rgba_int(132, 116, 96, 100),
            width=max(2, int(3 * scale)),
        )

    # الحزام
    belt_y = shoulder_y + 96 * scale
    belt_half_w = 50 * scale
    fdraw.rectangle(
        [shoulder_x - belt_half_w, belt_y - 8 * scale, shoulder_x + belt_half_w, belt_y + 8 * scale],
        fill=rgba_int(114, 44, 34, 230),
    )

    # العباءة الجانبية
    cloak_sway = body_sway * 1.1 + math.sin(t * 1.3 + phase_offset) * (4.0 * scale)
    left_cloak = [
        (shoulder_x - 48 * scale, shoulder_y - 4 * scale),
        (shoulder_x - 98 * scale + cloak_sway * 0.4, shoulder_y + 94 * scale),
        (hip_x - 118 * scale + cloak_sway, bot_y_val - 4 * scale),
        (hip_x - 32 * scale + cloak_sway * 0.3, bot_y_val - 2 * scale),
        (shoulder_x - 22 * scale, shoulder_y + 112 * scale),
    ]
    right_cloak = [
        (shoulder_x + 48 * scale, shoulder_y - 4 * scale),
        (shoulder_x + 98 * scale + cloak_sway * 0.4, shoulder_y + 94 * scale),
        (hip_x + 118 * scale + cloak_sway, bot_y_val - 4 * scale),
        (hip_x + 32 * scale + cloak_sway * 0.3, bot_y_val - 2 * scale),
        (shoulder_x + 22 * scale, shoulder_y + 112 * scale),
    ]
    fdraw.polygon(left_cloak, fill=r_col)
    fdraw.polygon(right_cloak, fill=r_col)

    # الذراع واليد (إشارة هادئة عند الكلام أو إنصات)
    hand_swing = speaking * math.sin(t * 3.8 + phase_offset) * (12.0 * scale)
    hand_lift = math.cos(t * 1.5 + phase_offset) * (6.0 * scale) + speaking * (15.0 * scale)

    active_sh_x = shoulder_x + hand_side * (50 * scale)
    active_sh_y = shoulder_y + 16 * scale
    elbow_x = active_sh_x + hand_side * (28 * scale) + hand_swing * 0.35
    elbow_y = active_sh_y + 44 * scale - hand_lift * 0.35
    hand_x = elbow_x + hand_side * (18 * scale) + hand_swing * 0.75
    hand_y = elbow_y - 26 * scale - hand_lift * 0.65

    arm_w = max(8, int(21 * scale))
    fdraw.line([(active_sh_x, active_sh_y), (elbow_x, elbow_y), (hand_x, hand_y)], fill=r_col, width=arm_w)
    palm_r = 12 * scale
    fdraw.ellipse([hand_x - palm_r, hand_y - palm_r * 0.8, hand_x + palm_r, hand_y + palm_r * 0.8], fill=rgba_int(218, 188, 152, 240))

    other_side = -hand_side
    o_sh_x = shoulder_x + other_side * (48 * scale)
    o_sh_y = shoulder_y + 18 * scale
    o_el_x = o_sh_x + other_side * (18 * scale)
    o_el_y = o_sh_y + 56 * scale
    o_hd_x = o_el_x + other_side * (12 * scale)
    o_hd_y = o_el_y + 34 * scale
    fdraw.line([(o_sh_x, o_sh_y), (o_el_x, o_el_y), (o_hd_x, o_hd_y)], fill=r_col, width=arm_w)
    fdraw.ellipse([o_hd_x - 11 * scale, o_hd_y - 9 * scale, o_hd_x + 11 * scale, o_hd_y + 9 * scale], fill=rgba_int(218, 188, 152, 235))

    # العمامة والرداء حول الرقبة
    scarf_y = shoulder_y + 4 * scale
    fdraw.ellipse([shoulder_x - 52 * scale, scarf_y - 14 * scale, shoulder_x + 52 * scale, scarf_y + 18 * scale], fill=tb_col)

    turban_y = head_y - 20 * scale
    fdraw.ellipse([head_x - 40 * scale, turban_y - 24 * scale, head_x + 40 * scale, turban_y + 16 * scale], fill=tb_col)
    fdraw.line(
        [(head_x - 30 * scale, turban_y - 5 * scale), (head_x + 30 * scale, turban_y + 3 * scale)],
        fill=rgba_int(tu_col[0], tu_col[1], tu_col[2], 145),
        width=max(2, int(4 * scale)),
    )

    fig_layer = fig_layer.filter(ImageFilter.GaussianBlur(radius=1.2))

    # الهالة النورانية والوجه بدون ملامح كارتونية
    glow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow_layer)

    halo_base = 112.0 if is_prophet else 68.0
    halo_r = (halo_base + 14 * speaking + 10 * mouth_pulse) * scale
    gdraw.ellipse(
        [head_x - halo_r * 1.75, head_y - halo_r * 1.75, head_x + halo_r * 1.75, head_y + halo_r * 1.75],
        fill=rgba_int(255, 212, 128, 64 if is_prophet else 34),
    )
    gdraw.ellipse(
        [head_x - halo_r * 1.15, head_y - halo_r * 1.15, head_x + halo_r * 1.15, head_y + halo_r * 1.15],
        fill=rgba_int(255, 236, 182, 120 if is_prophet else 65),
    )

    face_r = 32 * scale
    gdraw.ellipse(
        [head_x - face_r, head_y - face_r * 1.05, head_x + face_r, head_y + face_r * 1.1],
        fill=rgba_int(255, 250, 232, 235 if is_prophet else 190),
    )

    if mouth_pulse > 0.08 and is_prophet:
        mouth_y = head_y + 12 * scale + mouth_pulse * (3.0 * scale)
        mouth_rx = (8.0 + 6.0 * mouth_pulse) * scale
        mouth_ry = (4.0 + 7.0 * mouth_pulse) * scale
        gdraw.ellipse(
            [head_x - mouth_rx, mouth_y - mouth_ry, head_x + mouth_rx, mouth_y + mouth_ry],
            fill=rgba_int(255, 255, 248, 95.0 + 125.0 * mouth_pulse),
        )

    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=20 * scale))

    composed = Image.alpha_composite(canvas.convert("RGBA"), fig_layer)
    composed = Image.alpha_composite(composed, glow_layer)
    canvas.paste(composed.convert("RGB"), (0, 0))


def apply_logo_overlay(canvas: Image.Image, logo_path: str) -> Image.Image:
    if not logo_path or not os.path.exists(logo_path):
        return canvas
    try:
        logo = Image.open(logo_path).convert("RGBA")
        target_w = 136
        ratio = target_w / max(1, logo.width)
        target_h = max(1, int(logo.height * ratio))
        logo = logo.resize((target_w, target_h), Image.Resampling.LANCZOS)
        margin_x = 42
        margin_y = 64
        base_rgba = canvas.convert("RGBA")
        base_rgba.alpha_composite(logo, (margin_x, margin_y))
        return base_rgba.convert("RGB")
    except Exception:
        return canvas


def render_frame(
    frame_idx: int,
    timed_segments: List[Tuple[str, float, float]],
) -> Image.Image:
    t = frame_idx / FPS
    speaking, mouth_pulse = speech_activity_and_mouth_pulse(t, timed_segments)

    frame, horizon_y = build_tent_environment(t)
    ground_y = horizon_y + 225

    # الصف الخلفي من الصحابة داخل الخيمة
    back_companions = [
        (WIDTH * 0.22, ground_y - 24, 0.72, 0.4, (86, 68, 52), (208, 196, 174), (62, 86, 70)),
        (WIDTH * 0.37, ground_y - 32, 0.75, 1.2, (74, 84, 98), (212, 202, 182), (90, 72, 50)),
        (WIDTH * 0.63, ground_y - 32, 0.75, 2.0, (84, 66, 92), (206, 196, 178), (68, 82, 102)),
        (WIDTH * 0.78, ground_y - 24, 0.72, 2.8, (104, 70, 44), (212, 202, 182), (86, 66, 48)),
    ]
    for idx_c, (cx_p, by_p, sc_p, ph_p, rb_c, tn_c, tb_c) in enumerate(back_companions):
        draw_seated_figure(
            canvas=frame,
            cx=cx_p,
            base_y=by_p,
            scale=sc_p,
            t=t,
            phase_offset=ph_p,
            speaking=0.0,
            mouth_pulse=0.0,
            is_prophet=False,
            hand_side=1 if idx_c % 2 == 0 else -1,
            robe_tint=rb_c,
            tunic_tint=tn_c,
            turban_tint=tb_c,
        )

    # الصحابة على الجانبين داخل الخيمة
    mid_companions = [
        (WIDTH * 0.16, ground_y + 28, 0.84, 0.7, (72, 82, 96), (212, 202, 184), (96, 72, 48)),
        (WIDTH * 0.31, ground_y + 38, 0.86, 1.5, (108, 74, 46), (218, 208, 188), (64, 88, 74)),
        (WIDTH * 0.69, ground_y + 38, 0.86, 2.3, (84, 66, 92), (205, 196, 178), (68, 82, 102)),
        (WIDTH * 0.84, ground_y + 28, 0.84, 3.1, (94, 78, 52), (214, 204, 184), (58, 90, 68)),
    ]
    for idx_m, (cx_m, by_m, sc_m, ph_m, rb_m, tn_m, tb_m) in enumerate(mid_companions):
        draw_seated_figure(
            canvas=frame,
            cx=cx_m,
            base_y=by_m,
            scale=sc_m,
            t=t,
            phase_offset=ph_m,
            speaking=0.0,
            mouth_pulse=0.0,
            is_prophet=False,
            hand_side=-1 if idx_m % 2 == 0 else 1,
            robe_tint=rb_m,
            tunic_tint=tn_m,
            turban_tint=tb_m,
        )

    # النبي محمد ﷺ في موضع الصدارة داخل الخيمة
    draw_seated_figure(
        canvas=frame,
        cx=WIDTH * 0.50,
        base_y=ground_y + 14,
        scale=1.02,
        t=t,
        phase_offset=0.0,
        speaking=speaking,
        mouth_pulse=mouth_pulse,
        is_prophet=True,
        hand_side=1,
        robe_tint=(118, 78, 42),
        tunic_tint=(226, 214, 192),
        turban_tint=(52, 94, 68),
    )

    # صف أقرب للحضور حوله
    front_companions = [
        (WIDTH * 0.24, ground_y + 84, 0.90, 1.0, (98, 72, 48), (214, 204, 184), (74, 86, 104)),
        (WIDTH * 0.76, ground_y + 84, 0.90, 2.6, (88, 66, 54), (210, 200, 180), (58, 90, 68)),
    ]
    for idx_f, (cx_f, by_f, sc_f, ph_f, rb_f, tn_f, tb_f) in enumerate(front_companions):
        draw_seated_figure(
            canvas=frame,
            cx=cx_f,
            base_y=by_f,
            scale=sc_f,
            t=t,
            phase_offset=ph_f,
            speaking=0.0,
            mouth_pulse=0.0,
            is_prophet=False,
            hand_side=-1 if idx_f % 2 == 0 else 1,
            robe_tint=rb_f,
            tunic_tint=tn_f,
            turban_tint=tb_f,
        )

    return apply_logo_overlay(frame, LOGO_PATH)


def render_chunk_video(
    start_frame: int,
    end_frame: int,
    timed_segments: List[Tuple[str, float, float]],
    out_chunk_mp4: str,
) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        for local_i, frame_idx in enumerate(range(start_frame, end_frame)):
            img = render_frame(frame_idx, timed_segments)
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
            render_chunk_video(start_f, end_f, timed_segments, chunk_path)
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
