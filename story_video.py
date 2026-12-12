import asyncio
import math
import random
import re
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter
import edge_tts

STORY_TEXT = (
    "خلق الله سيدنا آدم عليه السلام بيديه، وأسجد له الملائكة تكريماً وتشريفاً، "
    "وأسكنه الجنة هو وزوجه، ثم علمه الأسماء كلها ليبين فضله وعلمه."
)

VOICE = "ar-SA-HamedNeural"
AUDIO_FILE = "story_voice.mp3"
VIDEO_FILE = "output_short.mp4"

WIDTH = 1080
HEIGHT = 1920
FPS = 30

_rng = random.Random(2026)
PARTICLES = [
    {
        "x0": _rng.uniform(0, WIDTH),
        "y0": _rng.uniform(0, HEIGHT * 0.72),
        "r": _rng.uniform(1.8, 4.5),
        "freq_x": _rng.uniform(0.16, 0.40),
        "freq_y": _rng.uniform(0.12, 0.30),
        "amp_x": _rng.uniform(22, 68),
        "amp_y": _rng.uniform(14, 45),
        "phase": _rng.uniform(0, math.tau),
    }
    for _ in range(60)
]


async def generate_voice(text: str, output_path: str) -> None:
    communicate = edge_tts.Communicate(text=text, voice=VOICE)
    await communicate.save(output_path)


def get_audio_duration(audio_path: str) -> float:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def detect_silence_windows(audio_path: str) -> list[tuple[float, float]]:
    cmd = [
        "ffmpeg",
        "-i", audio_path,
        "-af", "silencedetect=noise=-32dB:d=0.22",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    log_text = result.stderr or ""

    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", log_text)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", log_text)]

    windows: list[tuple[float, float]] = []
    for i in range(min(len(starts), len(ends))):
        if ends[i] > starts[i]:
            windows.append((starts[i], ends[i]))
    return windows


def pause_resonance_factor(t: float, silences: list[tuple[float, float]]) -> float:
    best = 0.0
    for s_start, s_end in silences:
        if s_start - 0.15 <= t <= s_end + 0.15:
            mid = (s_start + s_end) * 0.5
            half_span = max(0.2, (s_end - s_start) * 0.5 + 0.15)
            dist = abs(t - mid)
            val = max(0.0, 1.0 - (dist / half_span))
            if val > best:
                best = val
    return best


def classify_story_mood(text: str) -> str:
    if any(k in text for k in ["دعاء", "استغفر", "خشوع", "سبح", "نادى", "رحمة"]):
        return "dawn"
    if any(k in text for k in ["نجاة", "بشرى", "فرج", "جنة", "نور", "فضل"]):
        return "sunset"
    return "twilight"


def organic_sway_algorithm(
    t: float, phase: float, scale: float, pause_factor: float
) -> tuple[float, float, float]:
    motion_damp = 1.0 - 0.45 * pause_factor
    primary = math.sin(t * 0.72 + phase)
    secondary = 0.32 * math.sin(t * 1.55 + phase * 1.7)
    dx = (primary + secondary) * 8.0 * scale * motion_damp

    breath = math.sin(t * 1.1 + phase * 0.8)
    dy = breath * 4.2 * scale * motion_damp

    robe_wave = (
        math.sin(t * 1.3 + phase) * 8.5 * scale
        + math.cos(t * 0.52 + phase) * 3.8 * scale
    ) * motion_damp
    return dx, dy, robe_wave


def radiant_veil_algorithm(
    base_img: Image.Image, cx: int, cy: int, t: float, scale: float, pause_factor: float
) -> None:
    halo = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    hdraw = ImageDraw.Draw(halo)

    pulse = 1.0 + (0.10 * math.sin(t * 1.65) + 0.04 * math.cos(t * 2.9)) * (1.0 - 0.35 * pause_factor)
    clarity_boost = 1.0 + 0.12 * pause_factor

    veil_rings = [
        (int(235 * pulse * scale), (245, 195, 85, 32)),
        (int(175 * pulse * scale), (255, 215, 115, 66)),
        (int(124 * pulse * scale), (255, 235, 160, 122)),
        (int(82 * pulse * scale * clarity_boost), (255, 248, 210, 198)),
        (int(48 * pulse * scale * clarity_boost), (255, 255, 245, 250)),
    ]

    for radius, color in veil_rings:
        if radius > 2:
            ox = math.sin(t * 1.1 + radius * 0.02) * 3.0 * scale
            oy = math.cos(t * 0.95 + radius * 0.02) * 3.0 * scale
            hdraw.ellipse(
                [cx + ox - radius, cy + oy - radius, cx + ox + radius, cy + oy + radius],
                fill=color,
            )

    num_beams = 14
    for i in range(num_beams):
        base_angle = (math.tau * i / num_beams) + t * 0.13
        mod = 0.65 + 0.35 * math.sin(t * 1.45 + i * 2.1)
        length = (145 + 52 * math.cos(t * 0.85 + i * 1.3)) * mod * scale
        ex = cx + math.cos(base_angle) * length
        ey = cy + math.sin(base_angle) * length * 0.85
        alpha = min(255, int((38 + 46 * mod) * (1.0 + 0.15 * pause_factor)))
        hdraw.line(
            [(cx, cy), (ex, ey)],
            fill=(255, 240, 180, alpha),
            width=max(4, int(7 * scale)),
        )

    halo = halo.filter(ImageFilter.GaussianBlur(radius=24))
    base_img.alpha_composite(halo)


def living_horizon_algorithm(t: float, duration: float, mood: str) -> Image.Image:
    progress = min(1.0, max(0.0, t / max(1.0, duration)))
    img = Image.new("RGBA", (WIDTH, HEIGHT), (10, 14, 26, 255))
    draw = ImageDraw.Draw(img)

    horizon_y = int(HEIGHT * 0.67 + math.sin(t * 0.35) * 14)

    if mood == "dawn":
        base_r, base_g, base_b = 18, 22, 42
        span_r, span_g, span_b = 76, 58, 56
    elif mood == "sunset":
        base_r, base_g, base_b = 20, 14, 28
        span_r, span_g, span_b = 88, 54, 34
    else:
        base_r, base_g, base_b = 11, 15, 30
        span_r, span_g, span_b = 64, 48, 38

    for y in range(0, horizon_y, 8):
        ratio = y / max(1, horizon_y)
        drift = progress * 18.0 + math.sin(t * 0.4 + ratio * 2.0) * 5.0
        r = max(0, min(255, int(base_r + ratio * span_r + drift)))
        g = max(0, min(255, int(base_g + ratio * span_g + drift * 0.6)))
        b = max(0, min(255, int(base_b + ratio * span_b - progress * 6.0)))
        draw.rectangle([0, y, WIDTH, y + 8], fill=(r, g, b, 255))

    for p in PARTICLES:
        px = (p["x0"] + math.sin(t * p["freq_x"] + p["phase"]) * p["amp_x"]) % WIDTH
        py = (p["y0"] + math.cos(t * p["freq_y"] + p["phase"]) * p["amp_y"]) % (horizon_y - 20)
        twinkle = 0.5 + 0.5 * math.sin(t * 1.85 + p["phase"] * 2.0)
        alpha = int(35 + 150 * twinkle)
        rad = p["r"] * (0.8 + 0.3 * twinkle)
        draw.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(255, 232, 165, alpha))

    w1 = math.sin(t * 0.45) * 16
    w2 = math.cos(t * 0.38) * 14
    terrain = [
        (0, horizon_y + 25),
        (int(WIDTH * 0.32), horizon_y - 30 + w1),
        (int(WIDTH * 0.68), horizon_y + 10 + w2),
        (WIDTH, horizon_y - 22 - w1 * 0.6),
        (WIDTH, HEIGHT),
        (0, HEIGHT),
    ]
    draw.polygon(terrain, fill=(20, 18, 30, 255))

    mist = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    mdraw = ImageDraw.Draw(mist)
    mx = math.sin(t * 0.6) * 20
    mdraw.ellipse(
        [WIDTH * 0.14 + mx, horizon_y + 50, WIDTH * 0.86 + mx, horizon_y + 260],
        fill=(240, 190, 90, 48),
    )
    mist = mist.filter(ImageFilter.GaussianBlur(radius=36))
    img.alpha_composite(mist)

    return img


def draw_character(
    canvas: Image.Image,
    anchor_x: float,
    anchor_y: float,
    scale: float,
    t: float,
    phase: float,
    pause_factor: float,
    robe_rgb: tuple[int, int, int],
    mantle_rgb: tuple[int, int, int],
) -> None:
    layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    dx, dy, robe_wave = organic_sway_algorithm(t, phase, scale, pause_factor)
    cx = anchor_x + dx
    cy = anchor_y + dy

    top_y = cy - 155 * scale
    bot_y = cy + 395 * scale
    top_half = 68 * scale
    bot_half = 158 * scale

    robe = [
        (cx - top_half, top_y),
        (cx + top_half, top_y),
        (cx + bot_half + robe_wave * 0.35, bot_y),
        (cx - bot_half + robe_wave * 0.35, bot_y),
    ]
    draw.polygon(robe, fill=(*robe_rgb, 248))

    for ratio, delta in [(-0.4, -24), (-0.12, 12), (0.18, -18), (0.42, -26)]:
        x_up = cx + top_half * ratio
        x_dn = cx + bot_half * ratio + robe_wave * 0.3
        shade = (
            max(0, min(255, robe_rgb[0] + delta)),
            max(0, min(255, robe_rgb[1] + delta)),
            max(0, min(255, robe_rgb[2] + delta)),
            145,
        )
        draw.line(
            [(x_up, top_y + 15 * scale), (x_dn, bot_y - 10 * scale)],
            fill=shade,
            width=max(3, int(6 * scale)),
        )

    mantle = [
        (cx - 102 * scale, top_y - 6 * scale),
        (cx + 102 * scale, top_y - 6 * scale),
        (cx + 122 * scale + robe_wave, top_y + 215 * scale),
        (cx + 34 * scale, top_y + 150 * scale),
        (cx - 34 * scale, top_y + 150 * scale),
        (cx - 122 * scale + robe_wave, top_y + 215 * scale),
    ]
    draw.polygon(mantle, fill=(*mantle_rgb, 235))

    head_cy = top_y - 54 * scale
    head_r = 42 * scale
    draw.ellipse(
        [cx - head_r, head_cy - head_r, cx + head_r, head_cy + head_r],
        fill=(*mantle_rgb, 170),
    )

    layer = layer.filter(ImageFilter.GaussianBlur(radius=2.2))
    canvas.alpha_composite(layer)

    radiant_veil_algorithm(canvas, int(cx), int(head_cy), t, scale, pause_factor)


def render_frame(
    frame_idx: int,
    duration: float,
    mood: str,
    silences: list[tuple[float, float]],
) -> Image.Image:
    t = frame_idx / FPS
    pause_factor = pause_resonance_factor(t, silences)
    scene = living_horizon_algorithm(t, duration, mood)
    horizon_y = int(HEIGHT * 0.67)

    draw_character(
        canvas=scene,
        anchor_x=WIDTH * 0.37,
        anchor_y=horizon_y + 155,
        scale=1.05,
        t=t,
        phase=0.0,
        pause_factor=pause_factor,
        robe_rgb=(52, 46, 68),
        mantle_rgb=(135, 102, 54),
    )

    draw_character(
        canvas=scene,
        anchor_x=WIDTH * 0.64,
        anchor_y=horizon_y + 190,
        scale=0.92,
        t=t,
        phase=1.35,
        pause_factor=pause_factor,
        robe_rgb=(44, 56, 72),
        mantle_rgb=(158, 122, 68),
    )

    return scene.convert("RGB")


def build_video(audio_path: str, output_path: str, mood: str) -> None:
    duration = get_audio_duration(audio_path) + 0.5
    silences = detect_silence_windows(audio_path)
    total_frames = int(duration * FPS)

    cmd = [
        "ffmpeg",
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{WIDTH}x{HEIGHT}",
        "-pix_fmt", "rgb24",
        "-r", str(FPS),
        "-i", "-",
        "-i", audio_path,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "20",
        "-c:a", "aac",
        "-b:a", "192k",
        "-pix_fmt", "yuv420p",
        "-shortest",
        output_path,
    ]

    process = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert process.stdin is not None

    for frame_idx in range(total_frames):
        frame = render_frame(frame_idx, duration, mood, silences)
        process.stdin.write(frame.tobytes())

    process.stdin.close()
    process.wait()
    if process.returncode != 0:
        raise RuntimeError("فشل ffmpeg في إنشاء الفيديو")


async def main() -> None:
    mood = classify_story_mood(STORY_TEXT)
    await generate_voice(STORY_TEXT, AUDIO_FILE)
    if Path(AUDIO_FILE).exists():
        build_video(AUDIO_FILE, VIDEO_FILE, mood)
        print("تم إنشاء الفيديو بنجاح:", VIDEO_FILE)


if __name__ == "__main__":
    asyncio.run(main())
