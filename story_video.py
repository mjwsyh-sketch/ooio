import asyncio
import os
import shutil
import subprocess
import tempfile
from typing import List, Tuple

import edge_tts

VOICE = "ar-SA-HamedNeural"
OUTPUT_AUDIO = "khaybar_story_with_music.mp3"

STORY_SEGMENTS: List[Tuple[str, float]] = [
    (
        "في السنة السابعة للهجرة، وبعد صلح الحديبية، توجّه المسلمون بقيادة النبي محمد صلى الله عليه وآله نحو واحة خيبر شمال المدينة المنورة.",
        12.0,
    ),
    (
        "كانت خيبر منطقة حصينة تضم حصوناً متعددة مثل ناعم والصعب بن معاذ والزبير وأبي والقموص، وتشكل مركزاً للتهديد ضد المسلمين.",
        12.5,
    ),
    (
        "وصل المسلمون وبدأوا الحصار، فواجهوا مقاومة قوية ورمياً متواصلاً من أعالي الأسوار والحصون المنيعة.",
        11.5,
    ),
    (
        "استمر الحصار والقتال المتقطع، وسقطت بعض الحصون، بينما ظل حصن القموص في أقصى درجات المنعة والتحصين.",
        11.5,
    ),
    (
        "وفي مساء اليوم الذي سبق الفتح الحاسم، قال النبي صلى الله عليه وآله: لأعطين الراية غداً رجلاً يحب الله ورسوله ويحبه الله ورسوله، يفتح الله على يديه.",
        13.0,
    ),
    (
        "هزّت هذه الكلمة قلوب الصحابة، فبات كل واحد منهم يتطلع ويرجو أن يكون هو صاحب هذا الفضل العظيم.",
        11.5,
    ),
    (
        "فلما أصبحوا، غدا الصحابة إلى رسول الله وكل منهم يرجو أن تُدفع إليه الراية في هذا اليوم الفاصل.",
        11.5,
    ),
    (
        "سأل النبي صلى الله عليه وآله عن علي بن أبي طالب، فقيل إنه يشتكي من عينيه ويعاني رمداً شديداً يمنعه من وضوح الرؤية.",
        12.0,
    ),
    (
        "فأمر النبي بإحضاره، فجيء بعلي رضي الله عنه وهو يجد ألماً وثقلاً في عينيه.",
        11.0,
    ),
    (
        "فتفل النبي صلى الله عليه وآله في عيني علي ودعا له، فبرئ من ساعته كأن لم يكن به وجع قط.",
        11.5,
    ),
    (
        "ثم دفع إليه الراية وأوصاه بالمضي بهدوء وثبات حتى يدعوهم إلى الإسلام ويبين لهم ما يجب عليهم من حق الله.",
        12.5,
    ),
    (
        "وقال له النبي: لأن يهدي الله بك رجلاً واحداً خير لك من أن يكون لك حمر النعم.",
        11.5,
    ),
    (
        "تقدم علي بالراية نحو الحصن، فخرج من خيبر فرسانهم وأبطالهم المعروفون بالبأس والقوة.",
        11.0,
    ),
    (
        "وتقدم منهم مرحب وهو في سلاحه ودرعه الكاملة، يرتجز في الساحة ويتحدى من يبارزه.",
        11.5,
    ),
    (
        "فبرز له الإمام علي رضي الله عنه في مبارزة حاسمة، فلم يلبث مرحب حتى سقط صريعاً وتراجع من حوله.",
        12.0,
    ),
    (
        "بعد مصرع مرحب، اشتد القتال والتحم المسلمون عند مدخل الحصن لاقتحامه وفتح أبوابه.",
        11.0,
    ),
    (
        "وفي قلب ذلك الاشتباك، احتاج علي رضي الله عنه إلى ساتر يحميه وسط كثافة المواجهة عند باب الحصن.",
        11.5,
    ),
    (
        "فاندفع نحو باب الحصن واقتلعه من مكانه، وجعله ترساً يذب به عن نفسه ويقتحم به حتى انفتح الحصن.",
        12.5,
    ),
    (
        "تذكر كتب التاريخ أن الباب كان ثقيلاً جداً لا يطيقه إلا عدد من الرجال الأقوياء مجتمعين.",
        11.5,
    ),
    (
        "ومع ذلك اقتلعه علي وحمله في القتال ثم ألقاه بعد إتمام الدخول، فبقيت الواقعة علامة خالدة في الشجاعة والقوة.",
        12.0,
    ),
    (
        "بفتح حصن القموص وسقوط خط الدفاع الرئيس، توالت استسلامات باقي حصون خيبر واحدة تلو الأخرى.",
        11.5,
    ),
    (
        "وطلب أهل خيبر الصلح من النبي صلى الله عليه وآله، فصالحهم على البقاء في الأرض مقابل شطر ما يخرج من ثمر وزرع.",
        12.5,
    ),
    (
        "أنهت غزوة خيبر التهديد المباشر شمال المدينة المنورة، وعززت مكانة الدولة الإسلامية واستقرارها.",
        11.5,
    ),
    (
        "بقيت معركة خيبر وقلع بابها شاهداً على الثبات والأخذ بالأسباب والتوكل على الله في اللحظات الحاسمة.",
        12.0,
    ),
]


def build_calm_music(duration: float, out_music_mp3: str) -> bool:
    if not shutil.which("ffmpeg"):
        return False

    dur = max(12.0, duration + 2.0)
    fade_out_start = max(1.0, dur - 2.5)

    filter_complex = (
        f"sine=frequency=73.42:duration={dur:.2f},lowpass=f=220,volume=0.22[n1];"
        f"sine=frequency=110.00:duration={dur:.2f},lowpass=f=300,volume=0.16[n2];"
        f"sine=frequency=174.61:duration={dur:.2f},lowpass=f=420,volume=0.10[n3];"
        f"sine=frequency=220.00:duration={dur:.2f},lowpass=f=520,volume=0.07[n4];"
        f"anoisesrc=color=brown:amplitude=0.08:duration={dur:.2f},lowpass=f=170,volume=0.25[breeze];"
        f"[n1][n2][n3][n4][breeze]amix=inputs=5:duration=first:dropout_transition=3,"
        f"afade=t=in:st=0:d=2.0,afade=t=out:st={fade_out_start:.2f}:d=2.5,volume=0.85[calm]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-filter_complex",
        filter_complex,
        "-map",
        "[calm]",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        out_music_mp3,
    ]
    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return res.returncode == 0 and os.path.exists(out_music_mp3) and os.path.getsize(out_music_mp3) > 0


async def generate_audio_only(segments: List[Tuple[str, float]], out_mp3: str) -> None:
    current_t = 0.0
    narration_file = ""

    with tempfile.TemporaryDirectory() as tmpdir:
        part_files = []
        for idx, (text, fallback_dur) in enumerate(segments):
            part_path = os.path.join(tmpdir, f"part_{idx}.mp3")
            duration = fallback_dur
            communicate = edge_tts.Communicate(text=text, voice=VOICE)
            await asyncio.wait_for(communicate.save(part_path), timeout=25.0)

            if shutil.which("ffprobe"):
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
                    check=False,
                )
                try:
                    parsed = float(probe.stdout.strip())
                    if parsed > 0.2:
                        duration = parsed
                except ValueError:
                    pass

            part_files.append(part_path)
            current_t += duration + 0.35

        total_dur = max(15.0, current_t + 1.0)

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

        music_file = os.path.join(tmpdir, "calm_music.mp3")
        has_music = build_calm_music(total_dur, music_file)
        has_nar = os.path.exists(narration_file) and os.path.getsize(narration_file) > 0

        if has_nar and has_music:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    narration_file,
                    "-i",
                    music_file,
                    "-filter_complex",
                    "[0:a]volume=1.40[voice];[1:a]volume=0.14[bg];[voice][bg]amix=inputs=2:duration=first:dropout_transition=3[out]",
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
                check=True,
            )
        elif has_nar:
            shutil.copyfile(narration_file, out_mp3)


if __name__ == "__main__":
    asyncio.run(generate_audio_only(STORY_SEGMENTS, OUTPUT_AUDIO))
    print(f"Done: {OUTPUT_AUDIO}")
