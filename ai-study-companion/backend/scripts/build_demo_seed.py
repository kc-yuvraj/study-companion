"""
Build the original, rights-safe demo course seed used by Study Companion.

Run from backend/:
    python scripts/build_demo_seed.py

Outputs:
    seed/demo/uploads/*.pdf
    seed/demo/media/pages/*.png
    seed/demo/chunks.jsonl
    seed/demo/concepts.json
    seed/demo/graph.json
    seed/demo/bank.jsonl
    seed/demo/lessons.json
    seed/demo/subjects.json
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import fitz  # PyMuPDF

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.schemas import Chunk, QuestionFull  # noqa: E402

OUT = BACKEND / "seed" / "demo"
UPLOADS = OUT / "uploads"
PAGES = OUT / "media" / "pages"

SUBJECTS = [
    {
        "subject_id": "thermodynamics",
        "name": "Thermodynamics",
        "short_name": "Thermo",
        "exam_offset_days": 5,
        "priority": 1.0,
        "daily_minutes": 55,
        "color": "#1f6f54",
    },
    {
        "subject_id": "calculus",
        "name": "Calculus I",
        "short_name": "Calculus",
        "exam_offset_days": 9,
        "priority": 0.8,
        "daily_minutes": 35,
        "color": "#c56a32",
    },
]

TOPICS = [
    {"id": "thermo__laws", "name": "Laws & Foundations", "order": 1, "subject_id": "thermodynamics"},
    {"id": "thermo__cycles", "name": "Cycles & Engines", "order": 2, "subject_id": "thermodynamics"},
    {"id": "thermo__potential", "name": "Free Energy & Potential", "order": 3, "subject_id": "thermodynamics"},
    {"id": "calc__limits", "name": "Limits & Continuity", "order": 1, "subject_id": "calculus"},
    {"id": "calc__derivatives", "name": "Derivatives", "order": 2, "subject_id": "calculus"},
    {"id": "calc__applications", "name": "Applications", "order": 3, "subject_id": "calculus"},
]

CONCEPTS = {
    "thermo__energy": {
        "name": "Internal Energy and the First Law",
        "topic": "thermo__laws",
        "subject_id": "thermodynamics",
        "has_formula": True,
        "aliases": ["first law", "delta U", "internal energy"],
    },
    "thermo__entropy": {
        "name": "Entropy and the Second Law",
        "topic": "thermo__laws",
        "subject_id": "thermodynamics",
        "has_formula": True,
        "aliases": ["entropy", "second law", "heat death"],
    },
    "thermo__boltzmann": {
        "name": "Boltzmann Entropy",
        "topic": "thermo__laws",
        "subject_id": "thermodynamics",
        "has_formula": True,
        "aliases": ["microstates", "k log W", "statistical entropy"],
    },
    "thermo__carnot": {
        "name": "Carnot Cycle and Efficiency",
        "topic": "thermo__cycles",
        "subject_id": "thermodynamics",
        "has_formula": True,
        "aliases": ["heat engine", "carnot efficiency", "reversible cycle"],
    },
    "thermo__free_energy": {
        "name": "Gibbs and Helmholtz Free Energy",
        "topic": "thermo__potential",
        "subject_id": "thermodynamics",
        "has_formula": True,
        "aliases": ["gibbs free energy", "helmholtz free energy", "spontaneity"],
    },
    "calc__limits": {
        "name": "Limits and Continuity",
        "topic": "calc__limits",
        "subject_id": "calculus",
        "has_formula": False,
        "aliases": ["limit", "continuous", "indeterminate form"],
    },
    "calc__derivative": {
        "name": "Definition of the Derivative",
        "topic": "calc__derivatives",
        "subject_id": "calculus",
        "has_formula": True,
        "aliases": ["difference quotient", "instantaneous rate", "tangent slope"],
    },
    "calc__chain": {
        "name": "Chain Rule",
        "topic": "calc__derivatives",
        "subject_id": "calculus",
        "has_formula": True,
        "aliases": ["composite function", "inner derivative", "outside derivative"],
    },
    "calc__optimization": {
        "name": "Optimization",
        "topic": "calc__applications",
        "subject_id": "calculus",
        "has_formula": False,
        "aliases": ["maximum", "minimum", "critical point", "closed interval"],
    },
}

EDGES = [
    ["thermo__energy", "thermo__entropy"],
    ["thermo__entropy", "thermo__boltzmann"],
    ["thermo__entropy", "thermo__carnot"],
    ["thermo__entropy", "thermo__free_energy"],
    ["calc__limits", "calc__derivative"],
    ["calc__derivative", "calc__chain"],
    ["calc__chain", "calc__optimization"],
]

# Each page is an original short lecture note written for this demo.
PAGES_BY_SUBJECT = {
    "thermodynamics": {
        "filename": "thermodynamics_notes.pdf",
        "title": "Thermodynamics: Energy, Entropy, and Cycles",
        "pages": [
            {
                "concept_ids": ["thermo__energy"],
                "topic": "thermo__laws",
                "title": "1. Internal Energy and the First Law",
                "body": (
                    "Thermodynamics tracks energy changes in a system. The internal energy U is the total "
                    "kinetic and potential energy of the particles inside the system. Heat Q is energy "
                    "transferred because of a temperature difference. Work W is energy transferred by a "
                    "force acting through a distance. Using the convention that W is work done by the "
                    "system, the first law of thermodynamics is Delta U = Q - W. Energy is conserved: it "
                    "is not created or destroyed, only transferred or transformed. For example, if a gas "
                    "absorbs 400 J of heat and does 150 J of work on its surroundings, its internal energy "
                    "rises by 400 - 150 = 250 J. A common sign mistake is to add work done by the gas; "
                    "work done by the system removes energy from the system."
                ),
            },
            {
                "concept_ids": ["thermo__entropy"],
                "topic": "thermo__laws",
                "title": "2. Entropy and the Second Law",
                "body": (
                    "Entropy S is a state function that measures how energy is spread among the "
                    "accessible microscopic arrangements of a system. For a reversible transfer at "
                    "absolute temperature T, the entropy change of the surroundings or reservoir is "
                    "Delta S = Q_rev / T, with T in kelvin. The second law says that for an isolated "
                    "system the total entropy can never decrease: Delta S_total is greater than or equal "
                    "to zero. The entropy change is zero for an ideal reversible process and positive "
                    "for a real irreversible process. This is why heat flows spontaneously from hot to "
                    "cold, never the reverse without external work. Entropy is not a force or a substance; "
                    "it is a bookkeeping quantity for energy dispersal."
                ),
            },
            {
                "concept_ids": ["thermo__boltzmann", "thermo__entropy"],
                "topic": "thermo__laws",
                "title": "3. Boltzmann Entropy: Counting Microstates",
                "body": (
                    "Boltzmann connected macroscopic entropy to microscopic possibilities. If a system "
                    "has Omega accessible microstates with equal probability, its entropy is S = k_B "
                    "ln(Omega), where k_B = 1.38 x 10^-23 J/K is Boltzmann's constant and ln is the "
                    "natural logarithm. A macrostate with more arrangements has higher entropy. If "
                    "Omega doubles, entropy increases by k_B ln(2). For Omega = 4, the ratio S / k_B "
                    "is ln(4), about 1.386. A common misconception is that S is proportional to Omega; "
                    "it is proportional to the logarithm of Omega. This formula explains why entropy "
                    "grows when constraints are removed and particles can occupy more arrangements."
                ),
            },
            {
                "concept_ids": ["thermo__carnot", "thermo__entropy"],
                "topic": "thermo__cycles",
                "title": "4. Heat Engines and the Carnot Cycle",
                "body": (
                    "A heat engine takes heat Q_H from a hot reservoir at T_H, converts part of it into "
                    "work W, and rejects the rest Q_C to a cold reservoir at T_C. Its thermal efficiency "
                    "is eta = W / Q_H = 1 - Q_C / Q_H. The Carnot cycle is the most efficient cycle "
                    "possible between two temperatures. It consists of two reversible isothermal steps "
                    "and two reversible adiabatic steps. Its efficiency depends only on the absolute "
                    "temperatures: eta_Carnot = 1 - T_C / T_H. For T_H = 600 K and T_C = 300 K, the "
                    "maximum efficiency is 1 - 300/600 = 0.50, or 50 percent. No real engine can exceed "
                    "this limit; real engines are lower because of friction, finite-time heat transfer, "
                    "and other irreversibilities."
                ),
            },
            {
                "concept_ids": ["thermo__free_energy", "thermo__entropy"],
                "topic": "thermo__potential",
                "title": "5. Free Energy: Helmholtz and Gibbs",
                "body": (
                    "Free energy combines energy and entropy so we can predict spontaneity at fixed "
                    "conditions. Helmholtz free energy is F = U - T S and is useful at fixed temperature "
                    "and volume. Gibbs free energy is G = H - T S, where H = U + P V is enthalpy, and is "
                    "useful at fixed temperature and pressure, the usual conditions for chemistry and "
                    "biology. At constant T and P, a process is spontaneous in the forward direction "
                    "when Delta G is less than zero. The relation Delta G = Delta H - T Delta S shows "
                    "the competition between enthalpy and entropy. A process with positive Delta H can "
                    "still be spontaneous if T Delta S is large enough. At equilibrium, Delta G = 0."
                ),
            },
            {
                "concept_ids": ["thermo__entropy"],
                "topic": "thermo__laws",
                "title": "6. Entropy in Open Systems",
                "body": (
                    "The second law applies to the universe, or to a system plus its surroundings, not "
                    "to an open system considered alone. A refrigerator can make the inside colder and "
                    "more ordered, and a living cell can build ordered molecules, because both are open "
                    "systems that exchange energy and matter with their surroundings. The entropy of "
                    "the local system may decrease, but the total entropy of the system plus the "
                    "surroundings still increases. A refrigerator pays for its local order by doing "
                    "electrical work and dumping extra heat into the room. A cell pays by releasing "
                    "heat and waste products. So local order is not a violation of the second law; it "
                    "is purchased by a larger increase in entropy outside."
                ),
            },
        ],
    },
    "calculus": {
        "filename": "calculus_notes.pdf",
        "title": "Calculus I: Limits, Derivatives, and Optimization",
        "pages": [
            {
                "concept_ids": ["calc__limits"],
                "topic": "calc__limits",
                "title": "1. Limits and Continuity",
                "body": (
                    "The limit of f(x) as x approaches a is the value L that f(x) gets arbitrarily close "
                    "to as x gets close to a, without requiring x to equal a. We write lim x->a f(x) = L. "
                    "A limit can exist even when f(a) is undefined. For example, (x^2 - 1)/(x - 1) is "
                    "undefined at x = 1, but it simplifies to x + 1 for x not equal to 1, so its limit as "
                    "x approaches 1 is 2. A function f is continuous at x = a when three things hold: "
                    "f(a) is defined, the limit as x approaches a exists, and the limit equals f(a). "
                    "Continuity means the graph has no hole or jump at that point. Limits are the "
                    "foundation for derivatives because instantaneous change is defined by a limit."
                ),
            },
            {
                "concept_ids": ["calc__derivative"],
                "topic": "calc__derivatives",
                "title": "2. The Derivative as a Limit",
                "body": (
                    "The derivative of f at x is the instantaneous rate of change of f with respect to "
                    "x. It is the slope of the tangent line at the point (x, f(x)). Formally, f'(x) = "
                    "lim h->0 [f(x + h) - f(x)] / h. The fraction inside the limit is the difference "
                    "quotient: rise over run between two nearby points. For f(x) = x^2, the difference "
                    "quotient simplifies to 2x + h, which approaches 2x as h approaches 0. That is why "
                    "the derivative of x^2 is 2x. If s(t) is position in metres at time t in seconds, "
                    "then s'(t) is velocity in metres per second. At t = 3 s, the velocity for s(t) = "
                    "t^2 is 2(3) = 6 m/s. The derivative is a rate with units: output units per input unit."
                ),
            },
            {
                "concept_ids": ["calc__chain"],
                "topic": "calc__derivatives",
                "title": "3. The Chain Rule",
                "body": (
                    "The chain rule differentiates a composite function, where one function is inside "
                    "another. If y = f(g(x)), then dy/dx = f'(g(x)) times g'(x). In words: differentiate "
                    "the outside function, keep the inside unchanged, then multiply by the derivative of "
                    "the inside. For y = (3x^2 + 1)^4, the outside is u^4 and the inside is u = 3x^2 + 1. "
                    "The derivative is 4(3x^2 + 1)^3 times 6x, which equals 24x(3x^2 + 1)^3. The inner "
                    "derivative is not optional. It appears because a change in x changes the inside "
                    "first and the outside responds to that change. Forgetting the inner derivative is "
                    "the most common chain-rule error."
                ),
            },
            {
                "concept_ids": ["calc__optimization", "calc__chain"],
                "topic": "calc__applications",
                "title": "4. Optimization on an Interval",
                "body": (
                    "Optimization means finding a maximum or minimum value of a function. A critical "
                    "point occurs where f'(x) = 0 or where f'(x) is undefined. Local extrema can occur "
                    "at critical points, but not every critical point is an extremum. To find the "
                    "absolute maximum and minimum of a continuous function on a closed interval [a, b], "
                    "check all critical points in (a, b) and both endpoints a and b, then compare the "
                    "function values. Endpoints matter: the highest point on a closed interval may be an "
                    "endpoint, not a critical point. The first derivative test checks how the sign of "
                    "f' changes; the second derivative test uses the sign of f'' when f' = 0. Always "
                    "state the domain and compare candidate values before concluding."
                ),
            },
        ],
    },
}


def chunk_id(subject_id: str, source: str, location: dict, text: str) -> str:
    raw = subject_id + source + json.dumps(location, sort_keys=True) + text[:50]
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def write_pdf_and_pages(subject_id: str, pack: dict) -> tuple[list[Chunk], dict[int, Chunk]]:
    filename = pack["filename"]
    pdf_path = UPLOADS / filename
    stem = Path(filename).stem
    doc = fitz.open()
    chunks: list[Chunk] = []
    by_page: dict[int, Chunk] = {}

    for page_num, page in enumerate(pack["pages"], start=1):
        full_text = page["title"] + "\n\n" + page["body"]
        fitz_page = doc.new_page(width=612, height=792)
        rect = fitz.Rect(54, 52, 558, 742)
        fontsize = 11.5
        while fontsize > 8:
            result = fitz_page.insert_textbox(
                rect, full_text, fontsize=fontsize, fontname="helv", lineheight=1.35
            )
            if result >= 0:
                break
            fontsize -= 0.5
        else:
            raise RuntimeError(f"Page text did not fit: {page['title']}")

        # Small footer for a document-like feel.
        fitz_page.insert_text(
            fitz.Point(54, 768),
            f"{pack['title']}  |  page {page_num}",
            fontsize=8,
            fontname="helv",
            color=(0.42, 0.42, 0.42),
        )

        image_name = f"{stem}_p{page_num}.png"
        pix = fitz_page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), alpha=False)
        pix.save(str(PAGES / image_name))

        cid = chunk_id(subject_id, filename, {"page": page_num}, page["body"])
        chunk = Chunk(
            id=cid,
            subject_id=subject_id,
            text=page["body"],
            type="pdf",
            source=filename,
            source_title=pack["title"],
            location={"page": page_num},
            image_path=f"pages/{image_name}",
            topic=page["topic"],
            concept_ids=page["concept_ids"],
            lang="en",
        )
        chunks.append(chunk)
        by_page[page_num] = chunk

    UPLOADS.mkdir(parents=True, exist_ok=True)
    PAGES.mkdir(parents=True, exist_ok=True)
    doc.save(str(pdf_path))
    doc.close()
    return chunks, by_page


# ---- Demo questions (answers are verified by construction; all are original) ----
QUESTIONS = [
    # Thermodynamics
    {
        "concept_id": "thermo__energy", "type": "mcq", "difficulty": 1, "page": 1,
        "question": "A gas absorbs 400 J of heat and does 150 J of work on its surroundings. Using Delta U = Q - W, what is Delta U?",
        "options": [("A", "250 J"), ("B", "550 J"), ("C", "-250 J"), ("D", "150 J")],
        "answer": "A", "explanation": "Delta U = Q - W = 400 J - 150 J = 250 J. Work done by the gas removes energy.",
        "misconceptions": {"B": "Adding work instead of subtracting work done by the system.", "C": "Reversing which term is subtracted."},
    },
    {
        "concept_id": "thermo__energy", "type": "numerical", "difficulty": 1, "page": 1,
        "question": "A gas absorbs 600 J of heat and does 200 J of work on its surroundings. Find the change in internal energy in joules (J).",
        "answer": "400", "unit": "J", "tolerance": 0.02,
        "explanation": "Delta U = Q - W = 600 J - 200 J = 400 J.",
    },
    {
        "concept_id": "thermo__entropy", "type": "mcq", "difficulty": 2, "page": 2,
        "question": "Which statement is always true for a process in an isolated system?",
        "options": [
            ("A", "The total entropy change is greater than or equal to zero."),
            ("B", "The entropy of every part of the system must increase."),
            ("C", "Entropy is conserved in every real process."),
            ("D", "Heat must flow from cold to hot to balance entropy."),
        ],
        "answer": "A", "explanation": "The second law requires total entropy of an isolated system not to decrease; for an ideal reversible process it is zero, otherwise positive.",
        "misconceptions": {"B": "Local entropy can decrease in open systems or subsystems; total entropy is what matters.", "C": "Entropy is conserved only in the ideal reversible limit."},
    },
    {
        "concept_id": "thermo__entropy", "type": "short", "difficulty": 2, "pages": [2, 6],
        "question": "A refrigerator makes the inside colder and more ordered. Explain why this does not violate the second law of thermodynamics.",
        "answer": "A refrigerator is an open system. The entropy of the cold interior can decrease, but the refrigerator does electrical work and releases extra heat to the warmer room. The total entropy of the room plus the refrigerator increases, so the second law is still satisfied.",
        "rubric": [
            "Identifies the refrigerator or interior as an open system that exchanges energy/work and heat with surroundings",
            "States that local/fridge entropy can decrease while total entropy of system plus surroundings increases",
            "Mentions electrical work input or extra heat released to the warmer surroundings as the cost",
        ],
        "misconceptions": ["Thinking the second law applies only to the cold interior in isolation."],
    },
    {
        "concept_id": "thermo__boltzmann", "type": "mcq", "difficulty": 2, "page": 3,
        "question": "A system changes so that its number of accessible microstates Omega doubles. What happens to its Boltzmann entropy S = k_B ln(Omega)?",
        "options": [
            ("A", "S doubles."),
            ("B", "S increases by k_B ln(2)."),
            ("C", "S stays the same."),
            ("D", "S decreases by k_B ln(2)."),
        ],
        "answer": "B", "explanation": "S_new - S_old = k_B(ln(2 Omega) - ln(Omega)) = k_B ln(2).",
        "misconceptions": {"A": "Entropy is proportional to the logarithm of Omega, not to Omega itself.", "D": "More microstates increases entropy, never decreases it."},
    },
    {
        "concept_id": "thermo__boltzmann", "type": "short", "difficulty": 2, "page": 3,
        "question": "Explain in one or two sentences what Omega means in S = k_B ln(Omega), and what happens to S if Omega increases.",
        "answer": "Omega is the number of accessible microscopic arrangements (microstates) consistent with the macroscopic state. Since ln(Omega) increases when Omega increases, entropy increases.",
        "rubric": [
            "Defines Omega as the number of accessible microstates or microscopic arrangements",
            "States that S increases with Omega",
            "Mentions the logarithmic relationship S = k_B ln(Omega)",
        ],
    },
    {
        "concept_id": "thermo__carnot", "type": "numerical", "difficulty": 2, "page": 4,
        "question": "A Carnot engine operates between a hot reservoir at 600 K and a cold reservoir at 300 K. What is its maximum theoretical efficiency? Enter the percentage with the unit %.",
        "answer": "50", "unit": "%", "tolerance": 0.02,
        "explanation": "eta = 1 - T_C / T_H = 1 - 300/600 = 0.50, which is 50%.",
    },
    {
        "concept_id": "thermo__carnot", "type": "mcq", "difficulty": 2, "page": 4,
        "question": "For an ideal Carnot engine, which change would increase the theoretical efficiency?",
        "options": [
            ("A", "Lower the cold-reservoir temperature while keeping the hot reservoir fixed."),
            ("B", "Raise the cold-reservoir temperature while keeping the hot reservoir fixed."),
            ("C", "Increase the working substance's mass without changing temperatures."),
            ("D", "Make the cycle irreversible."),
        ],
        "answer": "A", "explanation": "eta_C = 1 - T_C/T_H, so decreasing T_C (or increasing T_H) increases efficiency. It does not depend on the working substance.",
        "misconceptions": {"B": "Raising T_C makes T_C/T_H larger and efficiency smaller.", "C": "Carnot efficiency is independent of the amount of working substance.", "D": "Irreversibility reduces efficiency."},
    },
    {
        "concept_id": "thermo__free_energy", "type": "mcq", "difficulty": 3, "page": 5,
        "question": "At constant temperature and pressure, which condition makes a process spontaneous in the forward direction?",
        "options": [
            ("A", "Delta G is less than zero."),
            ("B", "Delta G is greater than zero."),
            ("C", "Delta G equals zero."),
            ("D", "Delta H must always be negative."),
        ],
        "answer": "A", "explanation": "At constant T and P, negative Delta G means the forward process is spontaneous. Delta H alone is not enough.",
        "misconceptions": {"B": "Positive Delta G means non-spontaneous in the forward direction.", "C": "Delta G = 0 describes equilibrium.", "D": "A positive Delta H can still give negative Delta G if T Delta S is larger."},
    },
    {
        "concept_id": "thermo__free_energy", "type": "short", "difficulty": 3, "page": 5,
        "question": "A process has Delta H = +20 kJ/mol and Delta S = +100 J/(mol K) at 298 K. Using Delta G = Delta H - T Delta S, explain whether the forward process is spontaneous.",
        "answer": "Convert units: T Delta S = 298 K x 0.100 kJ/(mol K) = 29.8 kJ/mol. Then Delta G = 20 - 29.8 = -9.8 kJ/mol, which is negative, so the forward process is spontaneous at 298 K.",
        "rubric": [
            "Converts Delta S from J to kJ or T Delta S to kJ/mol consistently",
            "Computes T Delta S as about 29.8 kJ/mol (or Delta G about -9.8 kJ/mol)",
            "Applies the sign rule: negative Delta G means spontaneous in the forward direction",
        ],
    },
    # Calculus
    {
        "concept_id": "calc__limits", "type": "mcq", "difficulty": 1, "page": 1,
        "question": "What is lim x->1 of (x^2 - 1)/(x - 1)?",
        "options": [("A", "0"), ("B", "1"), ("C", "2"), ("D", "The limit does not exist")],
        "answer": "C", "explanation": "For x != 1, (x^2 - 1)/(x - 1) = x + 1, which approaches 2 as x approaches 1.",
        "misconceptions": {"D": "Substituting x = 1 gives 0/0, but the limit examines nearby values, not x = 1 itself."},
    },
    {
        "concept_id": "calc__limits", "type": "short", "difficulty": 1, "page": 1,
        "question": "What three conditions must hold for a function f to be continuous at x = a?",
        "answer": "f(a) must be defined, the limit of f(x) as x approaches a must exist, and that limit must equal f(a).",
        "rubric": [
            "f(a) is defined",
            "The limit of f(x) as x approaches a exists",
            "The limit equals f(a)",
        ],
    },
    {
        "concept_id": "calc__derivative", "type": "mcq", "difficulty": 1, "page": 2,
        "question": "What is the derivative of f(x) = x^3?",
        "options": [("A", "x^2"), ("B", "3x^2"), ("C", "3x"), ("D", "x^4/4")],
        "answer": "B", "explanation": "By the power rule, d/dx x^n = n x^(n-1), so d/dx x^3 = 3x^2.",
        "misconceptions": {"A": "Forgetting to multiply by the original exponent.", "D": "That is an antiderivative, not a derivative."},
    },
    {
        "concept_id": "calc__derivative", "type": "numerical", "difficulty": 2, "page": 2,
        "question": "A particle moves so that its position is s(t) = t^2 metres after t seconds. What is its instantaneous velocity at t = 3 s? Enter the value with unit m/s.",
        "answer": "6", "unit": "m/s", "tolerance": 0.02,
        "explanation": "s'(t) = 2t, so s'(3) = 6 m/s.",
    },
    {
        "concept_id": "calc__chain", "type": "mcq", "difficulty": 2, "page": 3,
        "question": "What is the derivative of y = (3x^2 + 1)^4?",
        "options": [
            ("A", "4(3x^2 + 1)^3"),
            ("B", "24x(3x^2 + 1)^3"),
            ("C", "4(6x)^3"),
            ("D", "24x(3x^2 + 1)^4"),
        ],
        "answer": "B", "explanation": "Outside derivative: 4(3x^2 + 1)^3. Inner derivative: 6x. Product: 24x(3x^2 + 1)^3.",
        "misconceptions": {"A": "Forgot the inner derivative 6x.", "D": "The exponent on the inside factor should drop by one."},
    },
    {
        "concept_id": "calc__chain", "type": "short", "difficulty": 2, "page": 3,
        "question": "State the chain rule for y = f(g(x)) and explain why the inner derivative g'(x) is needed.",
        "answer": "dy/dx = f'(g(x)) g'(x). A change in x changes the inside g(x) at rate g'(x), and the outside f responds to that change through f'(g(x)); the two rates multiply.",
        "rubric": [
            "Correctly states dy/dx = f'(g(x)) times g'(x)",
            "Explains that the inside changes at rate g'(x)",
            "Indicates the outside responds through f'(g(x)) and the rates multiply",
        ],
    },
    {
        "concept_id": "calc__optimization", "type": "mcq", "difficulty": 2, "page": 4,
        "question": "To find the absolute maximum of a continuous function f on a closed interval [a, b], what should you check?",
        "options": [
            ("A", "Only points where f'(x) = 0."),
            ("B", "Only the endpoints a and b."),
            ("C", "Critical points in (a, b) and both endpoints a and b."),
            ("D", "Only points where f''(x) = 0."),
        ],
        "answer": "C", "explanation": "On a closed interval, absolute extrema occur at critical points or at endpoints; compare values at all candidates.",
        "misconceptions": {"A": "Endpoints can be the absolute maximum.", "B": "An interior critical point can be higher.", "D": "Inflection points are not the main candidates."},
    },
    {
        "concept_id": "calc__optimization", "type": "short", "difficulty": 2, "page": 4,
        "question": "Describe the steps for finding the absolute maximum and minimum of a continuous function on [a, b].",
        "answer": "Find critical points where f'(x) = 0 or is undefined inside (a, b), evaluate f at all those points and at the endpoints a and b, then compare the values. The largest is the absolute maximum and the smallest is the absolute minimum.",
        "rubric": [
            "Finds critical points where f'(x) = 0 or is undefined inside the interval",
            "Evaluates f at all critical points and both endpoints",
            "Compares the candidate values to identify the absolute max and min",
        ],
    },
]


def build_question(raw: dict, chunks_by_page: dict[int, Chunk], subject_id: str, qnum: int) -> QuestionFull:
    pages = raw.get("pages") or [raw["page"]]
    source_chunks = [chunks_by_page[p] for p in pages if p in chunks_by_page]
    cid = raw["concept_id"]
    qid = f"qd_{subject_id[:4]}_{qnum:02d}"
    base = dict(
        id=qid,
        subject_id=subject_id,
        type=raw["type"],
        question=raw["question"],
        topic=CONCEPTS[cid]["topic"],
        concept_ids=[cid],
        difficulty=raw.get("difficulty", 2),
        source_chunk_ids=[c.id for c in source_chunks],
        unit=raw.get("unit"),
        answer=str(raw["answer"]),
        explanation=raw.get("explanation", ""),
        verified=True,
        verify_notes={"seed": True, "note": "Original demo question authored with source page."},
        cluster_id=f"cluster_{qid}",
        tolerance=raw.get("tolerance", 0.01),
    )
    if raw["type"] == "mcq":
        base["options"] = [{"id": oid, "text": text} for oid, text in raw["options"]]
        base["option_misconceptions"] = raw.get("misconceptions", {})
    elif raw["type"] == "short":
        base["rubric"] = raw["rubric"]
    return QuestionFull(**base)


# ---- Micro-lessons and teach-back rubrics for seeded concepts ----
LESSONS = {
    "thermo__energy": {
        "title": "Internal Energy and the First Law",
        "summary": "Energy is conserved. Heat and work are two ways energy moves across a system boundary.",
        "sections": [
            {"heading": "Start with the system", "body": "Draw a box around the gas or object you are studying. Everything outside the box is the surroundings. Internal energy U is the energy stored inside the box."},
            {"heading": "Use the sign convention", "body": "With W defined as work done by the system: Delta U = Q - W. Heat entering the system adds energy; work done by the system removes energy."},
        ],
        "example": {"prompt": "A gas absorbs 400 J of heat and does 150 J of work. Find Delta U.", "steps": ["Q = +400 J because heat enters the gas.", "W = +150 J because the gas does work on the surroundings.", "Delta U = 400 - 150 = 250 J."], "answer": "250 J"},
        "takeaway": "First law: Delta U = Q - W (work done by system). If the gas does work, subtract it.",
        "common_mistake": "Adding work done by the system instead of subtracting it.",
        "teach_back_prompt": "Explain the first law of thermodynamics in your own words, including the sign convention for work done by a gas.",
        "key_points": [
            {"label": "Energy is conserved / internal energy changes by heat and work", "keywords": ["energy", "conserv", "internal energy", "delta u"]},
            {"label": "Heat entering adds energy; work done by the system removes energy", "keywords": ["heat", "absorb", "enter", "remov", "subtract", "minus", "work done by"]},
            {"label": "Uses Delta U = Q - W with consistent signs", "keywords": ["q - w", "q-w", "delta u", "equation", "first law"]},
        ],
        "follow_up": "Use the first law to predict the sign of Delta U when a gas is compressed while losing heat. Explain your sign choices.",
        "follow_up_keywords": ["positive", "negative", "work", "heat", "internal energy"],
    },
    "thermo__entropy": {
        "title": "Entropy and the Second Law",
        "summary": "Entropy tracks how energy is dispersed. In an isolated system, total entropy never decreases.",
        "sections": [
            {"heading": "Entropy is a state function", "body": "S depends on the current state, not the path taken. For a reversible exchange at absolute temperature T, Delta S = Q_rev / T. Temperature must be in kelvin."},
            {"heading": "The second law", "body": "For an isolated system, Delta S_total is greater than or equal to zero. It is zero only for an ideal reversible process. Real spontaneous processes increase total entropy."},
            {"heading": "Local order is allowed", "body": "Open systems such as refrigerators and living cells can lower their own entropy by exporting entropy and consuming energy. The universe's total entropy still rises."},
        ],
        "example": {"prompt": "A hot reservoir at 500 K transfers 1000 J spontaneously (irreversibly) to a cold reservoir at 300 K through a finite temperature difference. What is the total entropy change of the two reservoirs?", "steps": ["Hot reservoir loses heat: Delta S_hot = -1000/500 = -2 J/K.", "Cold reservoir gains heat: Delta S_cold = +1000/300 = +3.33 J/K.", "Total: -2 + 3.33 = +1.33 J/K. This is positive, so the heat transfer is spontaneous and irreversible."], "answer": "+1.33 J/K"},
        "takeaway": "Isolated system: Delta S_total >= 0. Local systems can become more ordered only by making the surroundings more disordered.",
        "common_mistake": "Applying the second law only to the cold part of a refrigerator.",
        "teach_back_prompt": "Explain entropy and the second law. Then explain how a refrigerator can make its inside colder without violating the law.",
        "key_points": [
            {"label": "Entropy measures energy dispersal or number of arrangements", "keywords": ["dispers", "spread", "arrang", "microstate", "disorder", "state function"]},
            {"label": "Second law: total entropy of an isolated system cannot decrease", "keywords": ["second law", "total entropy", "never decrease", "not decrease", "greater than", "increase"]},
            {"label": "Refrigerator/cell is open and pays with work/heat exported to surroundings", "keywords": ["open system", "surroundings", "work", "heat", "refrigerator", "local", "outside"]},
        ],
        "follow_up": "A student says: 'A refrigerator cools its interior, so entropy decreases and the second law is violated.' Correct the student in one or two sentences.",
        "follow_up_keywords": ["open", "surroundings", "total", "work", "heat", "increase", "not isolated"],
    },
    "thermo__boltzmann": {
        "title": "Boltzmann Entropy",
        "summary": "Entropy counts the microscopic arrangements consistent with a macroscopic state: S = k_B ln(Omega).",
        "sections": [
            {"heading": "What Omega means", "body": "Omega is the number of accessible microstates: distinct microscopic arrangements that look the same macroscopically."},
            {"heading": "Why a logarithm?", "body": "When independent systems combine, their numbers of arrangements multiply, but entropy should add. The logarithm turns multiplication into addition. S = k_B ln(Omega)."},
        ],
        "example": {"prompt": "A system has 4 equally likely microstates. What is S / k_B?", "steps": ["S = k_B ln(Omega)", "S / k_B = ln(4)", "ln(4) is about 1.386."], "answer": "1.386"},
        "takeaway": "More microstates means higher entropy, but entropy grows with ln(Omega), not Omega directly.",
        "common_mistake": "Writing S proportional to Omega instead of ln(Omega).",
        "teach_back_prompt": "Explain what Omega is in S = k_B ln(Omega), and why doubling Omega does not double entropy.",
        "key_points": [
            {"label": "Omega is the number of accessible microstates", "keywords": ["microstate", "arrangement", "possib", "omega", "ways"]},
            {"label": "S = k_B ln(Omega)", "keywords": ["k_b", "kb", "ln", "log", "formula", "s ="]},
            {"label": "Doubling Omega adds k_B ln 2 (not doubles S)", "keywords": ["ln 2", "ln(2)", "log 2", "increase by", "not double", "adds"]},
        ],
        "follow_up": "A system gains one more accessible microstate while keeping all old ones. Does entropy increase, and by what formula? Answer in one sentence.",
        "follow_up_keywords": ["increase", "ln", "log", "omega", "k_b", "kb"],
    },
    "thermo__carnot": {
        "title": "Carnot Cycle and Efficiency",
        "summary": "The Carnot cycle is the best possible heat engine between two temperatures. Its efficiency is set only by the absolute temperatures.",
        "sections": [
            {"heading": "Heat engine accounting", "body": "Heat Q_H enters from the hot reservoir, work W is produced, and Q_C is rejected to the cold reservoir. Efficiency eta = W/Q_H = 1 - Q_C/Q_H."},
            {"heading": "Carnot limit", "body": "For a reversible Carnot cycle, eta_C = 1 - T_C/T_H with T in kelvin. Real engines fall below this limit because of irreversibility."},
        ],
        "example": {"prompt": "A Carnot engine operates between 600 K and 300 K. Find its maximum efficiency.", "steps": ["Convert temperatures to kelvin (already done).", "eta_C = 1 - T_C/T_H = 1 - 300/600 = 0.50.", "As a percentage, 50%."], "answer": "50%"},
        "takeaway": "Carnot efficiency depends only on T_H and T_C in kelvin. No engine between those reservoirs can beat 1 - T_C/T_H.",
        "common_mistake": "Using Celsius temperatures or thinking a bigger engine has higher Carnot efficiency.",
        "teach_back_prompt": "Explain why the Carnot efficiency is 1 - T_C/T_H and why no real engine can exceed it.",
        "key_points": [
            {"label": "Efficiency is W/Q_H or 1 - Q_C/Q_H", "keywords": ["efficiency", "w/q", "q_h", "q_c", "work", "heat"]},
            {"label": "Use temperatures in kelvin", "keywords": ["kelvin", "absolute temperature", "t_c", "t_h"]},
            {"label": "Carnot limit comes from reversibility; real engines are lower due to irreversibility", "keywords": ["revers", "carnot", "limit", "maximum", "irrevers", "friction"]},
        ],
        "follow_up": "If T_C is lowered while T_H stays fixed, what happens to Carnot efficiency? Explain using the formula.",
        "follow_up_keywords": ["increase", "efficiency", "t_c", "lower", "formula", "1 -"],
    },
    "thermo__free_energy": {
        "title": "Gibbs and Helmholtz Free Energy",
        "summary": "Free energy combines enthalpy and entropy to predict spontaneity at fixed conditions.",
        "sections": [
            {"heading": "Two free energies", "body": "Helmholtz free energy F = U - TS is useful at fixed T and V. Gibbs free energy G = H - TS is useful at fixed T and P, which is common in chemistry and biology."},
            {"heading": "The sign rule", "body": "At constant T and P, Delta G < 0 means the forward process is spontaneous, Delta G = 0 means equilibrium, and Delta G > 0 is non-spontaneous. Delta G = Delta H - T Delta S."},
        ],
        "example": {"prompt": "At 298 K, a reaction has Delta H = +20 kJ/mol and Delta S = +100 J/(mol K). Is it spontaneous at constant T and P?", "steps": ["Convert Delta S to kJ: 0.100 kJ/(mol K).", "T Delta S = 298 x 0.100 = 29.8 kJ/mol.", "Delta G = 20 - 29.8 = -9.8 kJ/mol < 0, so yes, spontaneous."], "answer": "Yes, because Delta G is about -9.8 kJ/mol."},
        "takeaway": "At constant T and P, negative Delta G means spontaneous. Entropy can drive a process even when enthalpy opposes it.",
        "common_mistake": "Using Delta H alone to decide spontaneity or mixing J and kJ.",
        "teach_back_prompt": "Explain how the sign of Delta G decides spontaneity, and how Delta H and Delta S both affect it.",
        "key_points": [
            {"label": "At constant T and P, Delta G < 0 means spontaneous", "keywords": ["delta g", "g < 0", "negative", "spontaneous", "constant t", "pressure", "equilibrium"]},
            {"label": "Delta G = Delta H - T Delta S", "keywords": ["delta h", "t delta s", "g = h", "equation", "formula"]},
            {"label": "Enthalpy and entropy compete; T Delta S can overcome positive Delta H", "keywords": ["enthalpy", "entropy", "compet", "temperature", "t delta s", "overcome"]},
        ],
        "follow_up": "A reaction has positive Delta H and positive Delta S. Under what temperature condition is it more likely to be spontaneous? Explain in one sentence.",
        "follow_up_keywords": ["high temperature", "higher temperature", "large t", "t delta s", "entropy", "positive"],
    },
    "calc__limits": {
        "title": "Limits and Continuity",
        "summary": "A limit describes where a function is heading, even if the function is not defined at that exact point.",
        "sections": [
            {"heading": "Limits are about approach", "body": "lim x->a f(x) = L means f(x) can be made as close to L as we like by taking x close to a, but not equal to a. That is why 0/0 expressions can still have a limit after simplification."},
            {"heading": "Continuity in three checks", "body": "f is continuous at x = a when f(a) exists, the limit at a exists, and the two are equal. Continuity means no hole or jump at a."},
        ],
        "example": {"prompt": "Find lim x->1 (x^2 - 1)/(x - 1).", "steps": ["Factor the numerator: x^2 - 1 = (x - 1)(x + 1).", "Cancel x - 1 for x != 1 to get x + 1.", "Let x approach 1: the limit is 2."], "answer": "2"},
        "takeaway": "A limit ignores the value at the point itself; continuity requires the limit to match the actual function value.",
        "common_mistake": "Stopping at 0/0 and concluding the limit does not exist.",
        "teach_back_prompt": "Explain what a limit means and list the three conditions for a function to be continuous at x = a.",
        "key_points": [
            {"label": "Limit describes the value f(x) approaches as x approaches a", "keywords": ["approach", "close", "limit", "value", "not equal"]},
            {"label": "Continuity requires f(a) defined, limit exists, and limit equals f(a)", "keywords": ["defined", "exists", "equal", "f(a)", "continuous", "three"]},
            {"label": "A hole can be removed/limit can exist where f(a) is undefined", "keywords": ["hole", "undefined", "simplif", "cancel", "0/0"]},
        ],
        "follow_up": "The graph of f has a hole at x = 2, but the two sides approach the same height 5. Is f continuous at x = 2? Explain.",
        "follow_up_keywords": ["no", "not continuous", "undefined", "limit exists", "not equal", "hole"],
    },
    "calc__derivative": {
        "title": "Definition of the Derivative",
        "summary": "The derivative is the instantaneous rate of change: the limit of a difference quotient as the interval shrinks to zero.",
        "sections": [
            {"heading": "From average to instantaneous", "body": "The difference quotient [f(x+h)-f(x)]/h is the average rate over an interval of width h. Letting h approach 0 gives the instantaneous rate f'(x)."},
            {"heading": "Derivative is a rate with units", "body": "If s(t) is position in metres and t is time in seconds, s'(t) is velocity in m/s. Units of f' are units of f divided by units of x."},
        ],
        "example": {"prompt": "For s(t) = t^2 metres, find the velocity at t = 3 s.", "steps": ["Differentiate: s'(t) = 2t.", "Substitute t = 3: s'(3) = 6.", "Attach units: 6 m/s."], "answer": "6 m/s"},
        "takeaway": "f'(x) = lim h->0 [f(x+h)-f(x)]/h. Derivative is slope and instantaneous rate, with units.",
        "common_mistake": "Treating the derivative as just a formula and forgetting the limit definition or units.",
        "teach_back_prompt": "Explain the derivative as a limit of a difference quotient, and interpret its meaning and units for position versus time.",
        "key_points": [
            {"label": "Derivative is a limit of the difference quotient as h approaches 0", "keywords": ["limit", "h", "difference quotient", "approach", "0", "f(x+h)"]},
            {"label": "It represents instantaneous rate of change / tangent slope", "keywords": ["instantaneous", "rate", "slope", "tangent", "change"]},
            {"label": "Derivative has units of output per input (e.g. m/s)", "keywords": ["units", "m/s", "velocity", "per", "metres"]},
        ],
        "follow_up": "A car's position s(t) is measured in kilometres and t in hours. What are the units of s'(t), and what does s'(2) = 60 mean?",
        "follow_up_keywords": ["km/h", "kilometres per hour", "speed", "velocity", "rate", "60"],
    },
    "calc__chain": {
        "title": "Chain Rule",
        "summary": "Differentiate a composite function by multiplying the outside derivative by the derivative of the inside.",
        "sections": [
            {"heading": "Outside and inside", "body": "For y = f(g(x)), label the inner function u = g(x). Then y = f(u). The chain rule says dy/dx = dy/du times du/dx = f'(g(x)) g'(x)."},
            {"heading": "Inner derivative is mandatory", "body": "A change in x first changes g(x), and that change drives f. The factor g'(x) converts the input rate into the output rate."},
        ],
        "example": {"prompt": "Differentiate y = (3x^2 + 1)^4.", "steps": ["Inside u = 3x^2 + 1, outside u^4.", "Outside derivative: 4u^3 = 4(3x^2 + 1)^3.", "Inside derivative: u' = 6x.", "Multiply: 24x(3x^2 + 1)^3."], "answer": "24x(3x^2 + 1)^3"},
        "takeaway": "Chain rule: derivative of outside (inside unchanged) times derivative of inside.",
        "common_mistake": "Leaving out the inner derivative g'(x).",
        "teach_back_prompt": "State the chain rule and explain why the inner derivative appears when differentiating a composite function.",
        "key_points": [
            {"label": "Correct chain rule formula f'(g(x)) * g'(x)", "keywords": ["outside", "inside", "f'(g", "g'(x)", "multiply", "product", "chain"]},
            {"label": "Inner derivative is needed because x changes the inside first", "keywords": ["inner", "inside", "g'(x)", "6x", "change", "rate"]},
            {"label": "Applies to composite/nested functions", "keywords": ["composite", "nested", "function inside", "u =", "u="]},
        ],
        "follow_up": "For y = (2x + 5)^3, identify the inside function and the outside function, then state the first step of differentiating with the chain rule.",
        "follow_up_keywords": ["inside", "2x+5", "2x + 5", "outside", "cube", "u^3", "multiply 2", "derivative of inside"],
    },
    "calc__optimization": {
        "title": "Optimization",
        "summary": "Absolute extrema on a closed interval come from critical points or endpoints; compare all candidates.",
        "sections": [
            {"heading": "Candidates", "body": "A critical point is where f'(x) = 0 or f'(x) is undefined. Any interior local extremum must be a critical point, but not every critical point is an extremum."},
            {"heading": "Closed-interval algorithm", "body": "For a continuous f on [a, b], find critical points inside (a, b), evaluate f at each one and at a and b, then compare values. This catches both interior peaks and endpoint peaks."},
        ],
        "example": {"prompt": "Find the absolute maximum of f(x) = x^2 - 4x on [0, 5].", "steps": ["f'(x) = 2x - 4 = 0 gives critical point x = 2.", "Evaluate: f(0) = 0, f(2) = -4, f(5) = 5.", "Largest value is 5 at x = 5; the absolute maximum is 5."], "answer": "5 at x = 5"},
        "takeaway": "On a closed interval, check critical points AND endpoints, then compare values. The maximum may be at an endpoint.",
        "common_mistake": "Checking only critical points and ignoring interval endpoints.",
        "teach_back_prompt": "Describe how to find the absolute maximum and minimum of a continuous function on a closed interval, and why endpoints must be checked.",
        "key_points": [
            {"label": "Find critical points where f' = 0 or undefined", "keywords": ["critical", "f'(x)", "derivative", "zero", "undefined"]},
            {"label": "Evaluate at critical points and endpoints", "keywords": ["endpoint", "end point", "a and b", "evaluate", "closed interval", "both"]},
            {"label": "Compare candidate values for absolute max/min", "keywords": ["compare", "largest", "smallest", "highest", "lowest", "values"]},
        ],
        "follow_up": "A continuous function on [0, 4] has one critical point at x = 2 and f(2) = -1. At the endpoints, f(0) = 3 and f(4) = 2. What is the absolute maximum and where does it occur?",
        "follow_up_keywords": ["3", "x = 0", "x=0", "endpoint", "left"],
    },
}


def main() -> None:
    UPLOADS.mkdir(parents=True, exist_ok=True)
    PAGES.mkdir(parents=True, exist_ok=True)

    all_chunks: list[Chunk] = []
    chunks_by_subject_page: dict[tuple[str, int], Chunk] = {}

    for sid, pack in PAGES_BY_SUBJECT.items():
        chunks, by_page = write_pdf_and_pages(sid, pack)
        all_chunks.extend(chunks)
        for page_no, chunk in by_page.items():
            chunks_by_subject_page[(sid, page_no)] = chunk

    # Concept chunk_ids from actual chunks.
    concepts_out: dict[str, dict] = {}
    for cid, cdata in CONCEPTS.items():
        chunk_ids = [c.id for c in all_chunks if cid in c.concept_ids]
        concepts_out[cid] = {**cdata, "chunk_ids": chunk_ids}

    # Questions: qnum is global for stable ids.
    questions: list[QuestionFull] = []
    for i, raw in enumerate(QUESTIONS, start=1):
        subject_id = CONCEPTS[raw["concept_id"]]["subject_id"]
        page_map = {
            p: chunks_by_subject_page[(subject_id, p)]
            for p in (raw.get("pages") or [raw["page"]])
        }
        q = build_question(raw, page_map, subject_id, i)
        # Source chunks may be shared; use the subject's actual page map.
        questions.append(q)

    # Sanity checks: every question belongs to a known subject and points at real chunks.
    known_chunk_ids = {c.id for c in all_chunks}
    for q in questions:
        assert q.source_chunk_ids, f"No source chunks for {q.id}"
        assert set(q.source_chunk_ids) <= known_chunk_ids, f"Bad chunk ids for {q.id}"
        cid = q.concept_ids[0]
        assert cid in concepts_out and q.subject_id == concepts_out[cid]["subject_id"]

    graph = {
        "topics": TOPICS,
        "edges": EDGES,
        "subject_ids": [s["subject_id"] for s in SUBJECTS],
    }

    (OUT / "chunks.jsonl").write_text(
        "\n".join(c.model_dump_json() for c in all_chunks) + "\n", encoding="utf-8"
    )
    (OUT / "concepts.json").write_text(json.dumps(concepts_out, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT / "graph.json").write_text(json.dumps(graph, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT / "bank.jsonl").write_text(
        "\n".join(q.model_dump_json() for q in questions) + "\n", encoding="utf-8"
    )
    (OUT / "lessons.json").write_text(json.dumps(LESSONS, indent=2, ensure_ascii=False), encoding="utf-8")
    (OUT / "subjects.json").write_text(json.dumps(SUBJECTS, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Seed built at {OUT}")
    print(f"  chunks   : {len(all_chunks)}")
    print(f"  concepts : {len(concepts_out)}")
    print(f"  topics   : {len(TOPICS)}")
    print(f"  questions: {len(questions)}")
    print(f"  lessons  : {len(LESSONS)}")


if __name__ == "__main__":
    main()
