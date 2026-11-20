"""Build the small, redistributable synthetic M3 evaluation corpus."""

import hashlib
import json
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent
LICENSE = "CC0-1.0"
EN_CONTEXT = (
    "These notes use plain wording in a fictional demonstration guide. A reader "
    "can scan the heading, fact, and surrounding explanation to locate a detail. "
    "Similar general terms may appear near different institutions in this guide. "
    "This repeated background is intentional and does not define an additional "
    "service, schedule, price, or policy. The collection was assembled to study "
    "how retrieval handles longer passages and short questions. Every institution "
    "and policy here is invented. The paragraph is layout context, not evidence "
    "for a factual answer. The guide has no visitor information beyond the "
    "separate labeled statement on this page."
)
FA_CONTEXT = (
    "این متن زمینه‌ای بخشی از یک راهنمای نمایشی و ساختگی است. خواننده می‌تواند "
    "عنوان، واقعیت اصلی و توضیح پیرامون آن را برای یافتن یک نکته مرور کند. "
    "واژه‌های عمومی مشابه ممکن است نزدیک اطلاعات مکان‌های دیگر هم دیده شوند. "
    "این زمینهٔ تکرارشونده هیچ خدمت، زمان‌بندی، قیمت یا سیاست دیگری را تعریف "
    "نمی‌کند. این مجموعه برای بررسی بازیابی در متن‌های بلند و پرسش‌های کوتاه "
    "ساخته شده است. همهٔ مکان‌ها و قوانین آن خیالی هستند. این بند صرفاً برای "
    "زمینهٔ صفحه است و مدرک پاسخ factual نیست. راهنما جز جملهٔ جداگانهٔ این صفحه "
    "اطلاعات واقعی برای بازدیدکنندگان ندارد."
)

# Each pair describes the same synthetic fact in both languages. Keep each
# sentence short so every physical page contains several separately labeled
# evidence units while remaining within the application's chunk budget.
FACTS = [
    (
        "Cedar Library lends a member up to six books at once.",
        "عضو کتابخانهٔ سدر می‌تواند هم‌زمان حداکثر شش کتاب امانت بگیرد.",
        "How many books may one Cedar Library member borrow at a time?",
        "عضو کتابخانهٔ سدر در هر نوبت حداکثر چند کتاب می‌تواند امانت بگیرد؟",
    ),
    (
        "Standard Cedar Library loans are due after fourteen days.",
        "کتاب‌های امانت عادی کتابخانهٔ سدر باید پس از چهارده روز بازگردانده شوند.",
        "When are standard Cedar Library loans due?",
        "مهلت بازگرداندن کتاب‌های امانت عادی کتابخانهٔ سدر چند روز است؟",
    ),
    (
        "The Cedar Library return box is beside the north entrance.",
        "صندوق بازگرداندن کتاب کتابخانهٔ سدر کنار ورودی شمالی است.",
        "Where is the Cedar Library book return box?",
        "صندوق بازگرداندن کتاب کتابخانهٔ سدر کجا قرار دارد؟",
    ),
    (
        "The quiet study room at Cedar Library is on the second floor.",
        "اتاق مطالعهٔ آرام کتابخانهٔ سدر در طبقهٔ دوم قرار دارد.",
        "Which floor contains Cedar Library's quiet study room?",
        "اتاق مطالعهٔ آرام کتابخانهٔ سدر در کدام طبقه است؟",
    ),
    (
        "Cedar Library opens at 8:30 a.m. on weekdays.",
        "کتابخانهٔ سدر در روزهای کاری ساعت ۸:۳۰ صبح باز می‌شود.",
        "What time does Cedar Library open on weekdays?",
        "کتابخانهٔ سدر در روزهای کاری چه ساعتی باز می‌شود؟",
    ),
    (
        "Public visits at Sarv Observatory begin on Thursdays at 7 p.m.",
        "بازدید عمومی رصدخانهٔ سرو پنج‌شنبه‌ها ساعت ۱۹ آغاز می‌شود.",
        "On which day and at what time do public visits begin at Sarv Observatory?",
        "بازدید عمومی رصدخانهٔ سرو چه روزی و ساعت چند آغاز می‌شود؟",
    ),
    (
        "Student groups book Sarv Observatory visits through the Saba system.",
        "گروه‌های دانش‌آموزی بازدید رصدخانهٔ سرو را از طریق سامانهٔ صبا رزرو می‌کنند.",
        "Which system do student groups use to book Sarv Observatory visits?",
        "گروه‌های دانش‌آموزی برای رزرو بازدید رصدخانهٔ سرو از کدام سامانه استفاده می‌کنند؟",
    ),
    (
        "Sarv Observatory's solar camera is in the eastern dome.",
        "دوربین خورشیدی رصدخانهٔ سرو در گنبد شرقی قرار دارد.",
        "In which dome is the solar camera at Sarv Observatory?",
        "دوربین خورشیدی رصدخانهٔ سرو در کدام گنبد قرار دارد؟",
    ),
    (
        "Visitors must complete form 21 to use the mapping instrument at Sarv Observatory.",
        "بازدیدکنندگان برای استفاده از ابزار نقشه‌برداری رصدخانهٔ سرو باید فرم ۲۱ را تکمیل کنند.",
        "Which form must visitors complete to use Sarv Observatory's mapping instrument?",
        "بازدیدکنندگان برای استفاده از ابزار نقشه‌برداری رصدخانهٔ سرو باید کدام فرم را تکمیل کنند؟",
    ),
    (
        "Sarv Observatory closes to visitors at 10 p.m.",
        "رصدخانهٔ سرو ساعت ۲۲ برای بازدیدکنندگان تعطیل می‌شود.",
        "At what time does Sarv Observatory close to visitors?",
        "رصدخانهٔ سرو چه ساعتی برای بازدیدکنندگان تعطیل می‌شود؟",
    ),
    (
        "The Riverbend Museum's history gallery is on the first floor.",
        "تالار تاریخ موزهٔ ریوربند در طبقهٔ اول قرار دارد.",
        "On which floor is the Riverbend Museum history gallery?",
        "تالار تاریخ موزهٔ ریوربند در کدام طبقه قرار دارد؟",
    ),
    (
        "Riverbend Museum is closed every Monday.",
        "موزهٔ ریوربند هر دوشنبه تعطیل است.",
        "Which day is Riverbend Museum closed?",
        "موزهٔ ریوربند چه روزی تعطیل است؟",
    ),
    (
        "The Riverbend Museum audio guide is available in four languages.",
        "موزهٔ ریوربند سه‌شنبه‌ها کارگاه سفالگری برگزار می‌کند.",
        "In how many languages is the Riverbend Museum audio guide available?",
        "کارگاه سفالگری موزهٔ ریوربند چه روزی برگزار می‌شود؟",
    ),
    (
        "Children under twelve enter Riverbend Museum free of charge.",
        "در نگارخانهٔ غربی موزهٔ ریوربند دوازده نقاشی منظره نمایش داده می‌شود.",
        "Which children can enter Riverbend Museum without charge?",
        "در نگارخانهٔ غربی موزهٔ ریوربند چند نقاشی منظره نمایش داده می‌شود؟",
    ),
    (
        "Riverbend Museum guided tours start at 11 a.m. and 3 p.m.",
        "کمد امانت وسایل موزهٔ ریوربند کنار گیشهٔ شمالی است.",
        "At what times do guided tours start at Riverbend Museum?",
        "کمد امانت وسایل موزهٔ ریوربند کجا قرار دارد؟",
    ),
    (
        "Willow Garden's west gate opens at 6 a.m.",
        "باغ ویلو چهار برکه دارد.",
        "What time does the west gate at Willow Garden open?",
        "باغ ویلو چند برکه دارد؟",
    ),
    (
        "The rose collection at Willow Garden contains 32 varieties.",
        "کتابخانهٔ بذر باغ ویلو چهل گونه بذر دارد.",
        "How many rose varieties are in the Willow Garden collection?",
        "کتابخانهٔ بذر باغ ویلو چند گونه بذر دارد؟",
    ),
    (
        "Willow Garden's greenhouse is beside the south pond.",
        "کلاس‌های کمپوست باغ ویلو نخستین دوشنبهٔ هر ماه برگزار می‌شود.",
        "Where is the greenhouse at Willow Garden?",
        "کلاس‌های کمپوست باغ ویلو چه زمانی برگزار می‌شود؟",
    ),
    (
        "Willow Garden loans visitors a wheelchair at the east gate.",
        "گلخانهٔ باغ ویلو هر روز ظهر برای سی دقیقه بسته است.",
        "Where can a visitor borrow a wheelchair at Willow Garden?",
        "گلخانهٔ باغ ویلو هر روز ظهر برای چه مدتی بسته است؟",
    ),
    (
        "Willow Garden's guided bird walks begin at 7 a.m. on Saturdays.",
        "گالری ابزار آزمایشگاه اجتماعی هاربر سه چاپگر سه‌بعدی دارد.",
        "When do guided bird walks begin at Willow Garden?",
        "گالری ابزار آزمایشگاه اجتماعی هاربر چند چاپگر سه‌بعدی دارد؟",
    ),
    (
        "The Harbor Community Lab lends a microscope for two hours per visit.",
        "شب خانواده و علم آزمایشگاه اجتماعی هاربر نخستین جمعهٔ ماه برگزار می‌شود.",
        "How long may a visitor borrow a microscope at Harbor Community Lab?",
        "شب خانواده و علم آزمایشگاه اجتماعی هاربر چه زمانی برگزار می‌شود؟",
    ),
    (
        "Harbor Community Lab's robotics club meets on Wednesdays.",
        "آزمایشگاه اجتماعی هاربر با هجده پنل خورشیدی برق‌گیری می‌کند.",
        "On which day does the Harbor Community Lab robotics club meet?",
        "آزمایشگاه اجتماعی هاربر چند پنل خورشیدی دارد؟",
    ),
    (
        "The Harbor Community Lab computer room has twelve workstations.",
        "آب‌سردکن آزمایشگاه اجتماعی هاربر کنار دیوار غربی قرار دارد.",
        "How many workstations are in the Harbor Community Lab computer room?",
        "آب‌سردکن آزمایشگاه اجتماعی هاربر کجا قرار دارد؟",
    ),
    (
        "Harbor Community Lab workshops require advance registration online.",
        "کتابخانهٔ سدر یکشنبه‌ها ساعت ده صبح قصه‌گویی کودکان دارد.",
        "How should visitors register for Harbor Community Lab workshops?",
        "قصه‌گویی کودکان کتابخانهٔ سدر چه زمانی برگزار می‌شود؟",
    ),
    (
        "The Harbor Community Lab's accessible entrance is on Pine Street.",
        "سخنرانی‌های عمومی نجوم رصدخانهٔ سرو نخستین سه‌شنبهٔ ماه برگزار می‌شود.",
        "Which street has the accessible entrance to Harbor Community Lab?",
        "سخنرانی‌های عمومی نجوم رصدخانهٔ سرو چه زمانی برگزار می‌شود؟",
    ),
]

# Cross-language prompts and references target evidence that exists only in the
# opposite-language PDF. Comparison facts intentionally have no same-language
# duplicate elsewhere in the corpus.
EN_QUESTIONS_FOR_PERSIAN_FACTS = [
    (
        "On which day does Riverbend Museum hold pottery workshops?",
        "Riverbend Museum holds pottery workshops on Tuesdays.",
    ),
    (
        "How many landscape paintings are in Riverbend Museum's west gallery?",
        "The west gallery displays twelve landscape paintings.",
    ),
    ("Where is Riverbend Museum's coat locker?", "It is beside the north ticket desk."),
    ("How many ponds are in Willow Garden?", "Willow Garden has four ponds."),
    (
        "How many seed varieties are in Willow Garden's seed library?",
        "It contains forty seed varieties.",
    ),
    (
        "When does Willow Garden hold compost classes?",
        "They are held on the first Monday of each month.",
    ),
    (
        "How long is Willow Garden's greenhouse closed at midday?",
        "It closes for thirty minutes each day at midday.",
    ),
    (
        "How many 3D printers are in Harbor Community Lab's tool gallery?",
        "The tool gallery has three 3D printers.",
    ),
    (
        "When is Harbor Community Lab's family science evening?",
        "It is held on the first Friday of each month.",
    ),
    (
        "How many solar panels power Harbor Community Lab?",
        "The lab has eighteen solar panels.",
    ),
    ("Where is Harbor Community Lab's water dispenser?", "It is beside the west wall."),
    ("When is Cedar Library's children's storytime?", "It is on Sundays at 10 a.m."),
    (
        "When does Sarv Observatory hold public astronomy talks?",
        "They are held on the first Tuesday of each month.",
    ),
]

PERSIAN_QUESTIONS_FOR_ENGLISH_FACTS = [
    (
        "راهنمای صوتی موزهٔ ریوربند به چند زبان در دسترس است؟",
        "راهنمای صوتی موزهٔ ریوربند به چهار زبان در دسترس است.",
    ),
    (
        "ورود کدام کودکان به موزهٔ ریوربند رایگان است؟",
        "کودکان زیر دوازده سال می‌توانند رایگان وارد موزهٔ ریوربند شوند.",
    ),
    (
        "تورهای راهنمای موزهٔ ریوربند چه ساعت‌هایی آغاز می‌شوند؟",
        "این تورها ساعت ۱۱ صبح و ۱۵ آغاز می‌شوند.",
    ),
    (
        "دروازهٔ غربی باغ ویلو چه ساعتی باز می‌شود؟",
        "دروازهٔ غربی باغ ویلو ساعت ۶ صبح باز می‌شود.",
    ),
    ("مجموعهٔ گل رز باغ ویلو چند گونه دارد؟", "مجموعهٔ گل رز باغ ویلو ۳۲ گونه دارد."),
    ("گلخانهٔ باغ ویلو کجا قرار دارد؟", "گلخانهٔ باغ ویلو کنار برکهٔ جنوبی است."),
    (
        "از کدام دروازهٔ باغ ویلو می‌توان ویلچر امانت گرفت؟",
        "ویلچر را می‌توان از دروازهٔ شرقی باغ ویلو امانت گرفت.",
    ),
    (
        "پیاده‌روی پرنده‌نگری باغ ویلو چه زمانی آغاز می‌شود؟",
        "این پیاده‌روی شنبه‌ها ساعت ۷ صبح آغاز می‌شود.",
    ),
    (
        "برای چه مدتی می‌توان میکروسکوپ آزمایشگاه هاربر را امانت گرفت؟",
        "میکروسکوپ را در هر نوبت می‌توان دو ساعت امانت گرفت.",
    ),
    (
        "باشگاه رباتیک آزمایشگاه هاربر چه روزی تشکیل می‌شود؟",
        "این باشگاه چهارشنبه‌ها تشکیل می‌شود.",
    ),
    (
        "اتاق رایانهٔ آزمایشگاه هاربر چند ایستگاه کاری دارد؟",
        "اتاق رایانه دوازده ایستگاه کاری دارد.",
    ),
    (
        "برای کارگاه‌های آزمایشگاه هاربر چگونه باید ثبت‌نام کرد؟",
        "ثبت‌نام کارگاه‌ها باید از پیش و به‌صورت اینترنتی انجام شود.",
    ),
    (
        "ورودی دسترس‌پذیر آزمایشگاه هاربر در کدام خیابان است؟",
        "این ورودی در خیابان پاین است.",
    ),
]

UNANSWERABLE = [
    (
        "Does Cedar Library charge a late return fee?",
        "آیا کتابخانهٔ سدر جریمهٔ دیرکرد می‌گیرد؟",
    ),
    (
        "What is the price of a Riverbend Museum annual pass?",
        "قیمت کارت سالانهٔ موزهٔ ریوربند چقدر است؟",
    ),
    (
        "Can visitors buy lunch at Willow Garden?",
        "آیا بازدیدکنندگان می‌توانند در باغ ویلو ناهار بخرند؟",
    ),
    (
        "Is parking free at Harbor Community Lab?",
        "آیا پارکینگ آزمایشگاه اجتماعی هاربر رایگان است؟",
    ),
    (
        "How many stars can be seen through Sarv Observatory's telescope tonight?",
        "امشب از تلسکوپ رصدخانهٔ سرو چند ستاره دیده می‌شود؟",
    ),
]

AMBIGUOUS = [
    ("Where is the entrance?", "ورودی کجاست؟"),
    ("When does it open?", "چه زمانی باز می‌شود؟"),
    ("How many are available?", "چندتا در دسترس است؟"),
    ("Which floor is it on?", "در کدام طبقه است؟"),
    ("Where can I borrow one?", "از کجا می‌توانم یکی امانت بگیرم؟"),
]


def write_pdf(path: Path, lang: str, facts: list[str]) -> None:
    with pymupdf.open() as pdf:
        for page_index in range(len(facts)):
            page = pdf.new_page(width=595, height=842)
            direction = "rtl" if lang == "fa" else "ltr"
            align = "right" if lang == "fa" else "left"
            heading = (
                "راهنمای مکان‌های شهری" if lang == "fa" else "Community Places Guide"
            )
            context = FA_CONTEXT if lang == "fa" else EN_CONTEXT
            html = (
                f'<div dir="{direction}"><h1 style="text-align:{align}">{heading}</h1>'
                + f"<p>{facts[page_index]}</p>"
                + f"<p>{context}</p>"
                + "</div>"
            )
            spare_height, scale = page.insert_htmlbox(
                page.rect + (55, 60, -55, -45),
                html,
                css=(
                    "body { font-size: 15pt; font-family: sans-serif; } "
                    "h1 { font-size: 24pt; color: #234351; } "
                    f"h1, p {{ text-align: {align}; margin-bottom: 20pt; }}"
                ),
                scale_low=1,
            )
            if spare_height < 0 or scale != 1:
                raise RuntimeError(
                    f"content did not fit on {path.name} page {page_index + 1}"
                )
        pdf.set_metadata(
            {
                "title": "Radbarg synthetic evaluation corpus",
                "author": "Radbarg project",
                "subject": "Original synthetic CC0 text",
                "creationDate": "D:20260101000000Z",
                "modDate": "D:20260101000000Z",
            }
        )
        pdf.subset_fonts()
        pdf.save(path, garbage=4, deflate=True)


def main() -> None:
    en_pdf = ROOT / "community-en.pdf"
    fa_pdf = ROOT / "community-fa.pdf"
    write_pdf(en_pdf, "en", [fact[0] for fact in FACTS])
    write_pdf(fa_pdf, "fa", [fact[1] for fact in FACTS])

    def fact_blocks(path: Path) -> list[str]:
        with pymupdf.open(path) as pdf:
            excerpts = []
            for page in pdf:
                paragraphs = [
                    block[4].strip()
                    for block in page.get_text("blocks")
                    if block[4].strip()
                ]
                if len(paragraphs) < 2:
                    raise RuntimeError("expected a heading and labeled fact block")
                excerpts.append(paragraphs[1])
            return excerpts

    en_excerpts = fact_blocks(en_pdf)
    fa_excerpts = fact_blocks(fa_pdf)

    documents = []
    for path, lang, source in (
        (en_pdf, "en", "Original synthetic English community guide"),
        (fa_pdf, "fa", "Original synthetic Persian community guide"),
    ):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        documents.append(
            {
                "document_id": digest,
                "path": path.name,
                "language": lang,
                "source": source,
                "license": LICENSE,
                "sha256": digest,
            }
        )
    manifest = {
        "corpus_version": "m3-v3",
        "cases_version": "m3-v3",
        "documents": documents,
    }
    (ROOT / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    cases: list[dict[str, object]] = []
    for index, (en_fact, fa_fact, en_q, fa_q) in enumerate(FACTS):
        page_number = index + 1
        split = "development" if index < 12 else "comparison"
        for lang, question, answer, evidence_lang, excerpt, document in (
            ("en", en_q, en_fact, "en", en_excerpts[index], documents[0]),
            ("fa", fa_q, fa_fact, "fa", fa_excerpts[index], documents[1]),
        ):
            cases.append(
                {
                    "id": f"{lang}-fact-{index + 1:02d}",
                    "split": split,
                    "question": question,
                    "question_language": lang,
                    "category": "direct_lookup",
                    "expected_behavior": "answer",
                    "reference_answer": answer,
                    "evidence": [
                        {
                            "document_id": document["document_id"],
                            "page_number": page_number,
                            "language": evidence_lang,
                            "excerpt": excerpt,
                        }
                    ],
                }
            )

    # Cross-language queries target facts present only in the opposite-language
    # PDF; there is no same-language translated duplicate to shortcut retrieval.
    for offset, index in enumerate(range(12, 25)):
        en_fact, fa_fact, _, _ = FACTS[index]
        en_question, en_reference = EN_QUESTIONS_FOR_PERSIAN_FACTS[offset]
        fa_question, fa_reference = PERSIAN_QUESTIONS_FOR_ENGLISH_FACTS[offset]
        page_number = index + 1
        cases.extend(
            [
                {
                    "id": f"en-fa-cross-{index + 1:02d}",
                    "split": "comparison",
                    "question": en_question,
                    "question_language": "en",
                    "category": "cross_language",
                    "expected_behavior": "answer",
                    "reference_answer": en_reference,
                    "evidence": [
                        {
                            "document_id": documents[1]["document_id"],
                            "page_number": page_number,
                            "language": "fa",
                            "excerpt": fa_excerpts[index],
                        }
                    ],
                },
                {
                    "id": f"fa-en-cross-{index + 1:02d}",
                    "split": "comparison",
                    "question": fa_question,
                    "question_language": "fa",
                    "category": "cross_language",
                    "expected_behavior": "answer",
                    "reference_answer": fa_reference,
                    "evidence": [
                        {
                            "document_id": documents[0]["document_id"],
                            "page_number": page_number,
                            "language": "en",
                            "excerpt": en_excerpts[index],
                        }
                    ],
                },
            ]
        )

    for index in range(5):
        en_fact, fa_fact, en_q, fa_q = FACTS[index]
        second = FACTS[index + 5]
        cases.append(
            {
                "id": f"multi-doc-{index + 1:02d}",
                "split": "development",
                "question": f"{en_q} Also, {second[2].lower()}",
                "question_language": "en",
                "category": "multiple_documents",
                "expected_behavior": "answer",
                "reference_answer": f"{en_fact} {second[0]}",
                "evidence": [
                    {
                        "document_id": documents[0]["document_id"],
                        "page_number": index + 1,
                        "language": "en",
                        "excerpt": en_excerpts[index],
                    },
                    {
                        "document_id": documents[0]["document_id"],
                        "page_number": index + 6,
                        "language": "en",
                        "excerpt": en_excerpts[index + 5],
                    },
                ],
            }
        )

    for index, (en_q, fa_q) in enumerate(UNANSWERABLE, start=1):
        cases.append(
            {
                "id": f"unanswerable-{index:02d}",
                "split": "development",
                "question": en_q,
                "question_language": "en",
                "category": "unanswerable",
                "expected_behavior": "abstain",
                "reference_answer": "The supplied guides do not provide this information.",
                "evidence": [],
            }
        )
        cases.append(
            {
                "id": f"fa-unanswerable-{index:02d}",
                "split": "development",
                "question": fa_q,
                "question_language": "fa",
                "category": "unanswerable",
                "expected_behavior": "abstain",
                "reference_answer": "این اطلاعات در راهنماهای ارائه‌شده نیست.",
                "evidence": [],
            }
        )

    for index, (en_q, fa_q) in enumerate(AMBIGUOUS, start=1):
        cases.append(
            {
                "id": f"ambiguous-{index:02d}",
                "split": "development",
                "question": en_q,
                "question_language": "en",
                "category": "ambiguous",
                "expected_behavior": "clarify",
                "reference_answer": "Which place or item do you mean?",
                "evidence": [],
            }
        )
        cases.append(
            {
                "id": f"fa-ambiguous-{index:02d}",
                "split": "development",
                "question": fa_q,
                "question_language": "fa",
                "category": "ambiguous",
                "expected_behavior": "clarify",
                "reference_answer": "منظورتان کدام مکان یا وسیله است؟",
                "evidence": [],
            }
        )

    with (ROOT / "cases.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for case in cases:
            stream.write(
                json.dumps(case, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
    print(f"Built {len(cases)} cases in {ROOT}")


if __name__ == "__main__":
    main()
