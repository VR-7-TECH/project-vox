"""Local text inference. The learner may route a question, never authorize a write."""

import math
import re
from collections import Counter
from dataclasses import dataclass

TRAIN = {
    "staff": "speak to a person|let me talk to someone|i need human help|put me through to a human|talk to an operator|transfer to an agent|representative|escalate this|customer service please|real person please|connect me with staff|supervisor|service team|let me reach a sales rep|talk to a clerk|assistant manager|could i speak to a human being|put somebody on the line|talk to your sales department|can i reach a member of your team",
    "review": "read that back|review the order|what is my total|repeat that|say it again|how much is it|tell me the total cost|could you repeat|read back my quote|repeat the price|summary|recap please|go over that again|amount due|full quote|final price|read order details|check my basket|list the line items|go through my shopping cart|what is in the basket|can i hear the invoice|tell me the grand total|let me hear that again|can i check what you wrote down|repeat the quotation",
    "why": "why these boxes|explain the split|why split the order|why did you change it|why change the size|how is the volume the same|how did you get that|explain the math|can you tell me how these amounts add up|why the substitution|why is it cheaper|why so many cartons|reason for the change|show me the calculation|explain quantities|how come the pack size changed|smaller cartons|what changed|how many liters is that|how much will i save|what are the savings|why this combination|how did you add those up|break down the numbers|what is the price difference",
    "stock": "what do you have in stock|do you have any water|check the inventory|how much rice is available|what can i buy|what can i order|do you carry cooking oil|is oil available|list products|what do you sell|catalog|check stock|stock check|on hand|which items are available|is there any left|remaining supply|show me your supplies|are there any products left|what is in the warehouse|what goods do you have|which products are on the shelf|what can we pick up from you",
    "status": "where is my order|what is the status|did that go through|is my order placed|what happened to the order|did you book it|check my order status|what is my order number|booked|is it placed|has the sale been completed|order status|did you receive my order|has it gone through|already ordered|did i already place it|order confirmation|is that submitted|did the transaction finish|is my purchase complete|has my submission arrived|have we ordered anything|is the order in|did you get the order|where can i find the receipt|do i have a confirmed order|what is the reference for my order|was that entered into your books|was a transaction id issued",
    "delivery": "where will it go|what time is the delivery|what address is on file|when will you deliver|which address|when does it arrive|delivery time|where are you sending it|tell me my shipping address|address please|what is the destination|when is the truck due|time slot|shipping location|drop off dock|arrival date|delivery window|how soon can it get to us|what is the earliest drop off|how early can the truck arrive|when can you get it to me",
    "help": "help me|how does this work|what should i say|what can you do|how do i start|getting started|how can i begin|instructions|give me an example|how do i order|walk me through this|how to use this|what is next|guide me|can you show me how to begin|what are the basics|how does ordering work|how do we get started|which steps do i follow to buy something",
    "order": "i would like number cases of bottled water|order number kilos of rice|we need number boxes of oil|number cases water|make that number boxes|change the rice to number kilos|number kilograms rice|add number cases|send me number boxes of cooking oil|please deliver number cases of sparkling water",
}
# Extra examples for question routing only. Full commands below still have priority.
TRAIN["staff"] += (
    "|is a person available to talk|is someone working at the counter|can i get a human from the warehouse"
)
TRAIN["delivery"] += "|which day is the delivery scheduled|what morning should i expect my order"
TRAIN["help"] += (
    "|how should i tell you what i need|what do you want me to say|give me my options for placing an order|what options do i have for using the service|i am lost here"
)
TRAIN["why"] += (
    "|is that the same volume after swapping packs|how does this substitution work|what makes the alternative less expensive|why is the box count different|how do those add up"
)
TRAIN["status"] += (
    "|is there a confirmation for that|check on my order|what is the booking reference|has my order finished processing"
)
TRAIN["review"] += "|say the quote again|can i get the total again"
TRAIN["delivery"] += (
    "|which dock have you chosen|is it coming to my receiving bay|which of the addresses will you use|will it arrive at the usual warehouse entrance"
)
TRAIN["help"] += (
    "|what information should i give you|what words can i say now|what details do you need first|tell me what i can say"
)
TRAIN["why"] += (
    "|help explain the math on the pack change|is that really as much as before|walk me through the substitution math"
)
TRAIN["review"] += (
    "|what does my basket come to|read the final figure|list what i'm getting|can you go through the total again|what's the whole order worth"
)
TRAIN["stock"] += (
    "|has the rice sold out|are you out of stock on water|are there any oil packs in storage"
)
# Additional buyer questions after reviewing the sixth regression set. The
# model can route a request for information, never authorize a pack change.
TRAIN["why"] += (
    "|will we still receive as much oil|is the amount of cooking oil unchanged"
    "|why is this cheaper now|does it come to the same amount with smaller packs"
    "|am i getting less oil|what is the savings on those cartons"
)
TRAIN["review"] += "|what's the bottom line here|remind me of the all in cost"
TRAIN["delivery"] += (
    "|could you check the delivery address|verify my shipping details"
    "|when should our staff be at the dock|what time should we be ready to receive it"
    "|can you double check where it's shipping"
)
TRAIN["stock"] += (
    "|can you ship any products today|which supplies are ready to ship|what goods can ship now"
    "|are you low on oil|how much is left in the warehouse"
)
TRAIN["help"] += (
    "|tell me about the ordering process|can you walk me through the steps"
    "|which choices do i have now|how do i proceed from here|what can i say next"
)


def features(t):
    words = re.sub(r"\d+", "number", t).split()
    # Domain concepts are features, not decisions. Training labels and example
    # similarity still determine the route. Keep all words for slot grammar.
    c = Counter("w:" + x for x in words)
    # "Amount" can refer to the invoice or to the volume of oil. Give the
    # model a shared feature for equivalent quantities across pack sizes.
    if re.search(r"\b(?:as much|same (?:amount|volume|quantity)|unchanged)\b", t):
        c["domain:equivalence"] += 3
    concepts = {
        "staff": "staff human operator person representative supervisor manager someone somebody team clerk agent rep",
        "cost": "price prices cost total amount charge bill quote balance subtotal",
        "repeat": "repeat recap read summary review remind invoice basket cart itemized quote quotation wrote written",
        "stock": "inventory stock available availability carry catalog sell supplies supply products warehouse goods shelf shelves",
        "arrival": "when where delivery deliver shipping ships arrive arrival truck address location dock destination window time early earliest soon late shipment van arrives scheduled morning",
        "status": "placed submitted booked status already receive received completed confirmation ordered transaction complete submission processed reference confirmed receipt books id finalized",
        "explanation": "why explain explanation math liters split reason calculation smaller changing substitute substitution saving savings save difference equivalent replacement alternatives swap swapping volume cheaper unchanged",
        "guide": "help guide example start started instructions begin basics tutorial steps process proceed choices",
    }
    for name, group in concepts.items():
        if any(word in words for word in group.split()):
            c["domain:" + name] += 2.8
    for x in words:
        s = "^" + x + "$"
        for i in range(len(s) - 2):
            c["c:" + s[i : i + 3]] += 0.36
    for a, b in zip(words, words[1:]):
        c[a + " " + b] += 0.75
    return c


class IntentModel:
    """Fit a TF-IDF nearest-neighbor model from the embedded, synthetic utterances."""

    def __init__(self):
        rows = [(label, features(x)) for label, v in TRAIN.items() for x in v.split("|")]
        df = Counter(f for _, c in rows for f in c)
        self.idf = {f: 1 + math.log((1 + len(rows)) / (1 + n)) for f, n in df.items()}
        self.rows = [(label, self.vector(c)) for label, c in rows]

    def vector(self, c):
        v = {f: x * self.idf.get(f, 1.4) for f, x in c.items()}
        length = math.sqrt(sum(x * x for x in v.values())) or 1
        return {f: x / length for f, x in v.items()}

    def predict(self, t):
        v = self.vector(features(t))
        scores = sorted(
            ((sum(x * v.get(f, 0) for f, x in row.items()), y) for y, row in self.rows),
            reverse=True,
        )
        votes = Counter()
        for score, y in scores[:4]:
            votes[y] += score**3
        label = votes.most_common(1)[0][0]
        best = max(s for s, y in scores if y == label)
        return (label if best >= 0.34 else "unknown", round(best, 3))


MODEL = IntentModel()
SMALL = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
NUM = {w: i for i, w in enumerate(SMALL)}
NUM.update(
    {
        w: 10 * i
        for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)
    }
)


def normalize(raw):
    t = raw.lower().strip().replace("’", "'").replace("i'd", "i would")
    # Impersonal "one" isn't a quantity when followed by a help verb.
    t = re.sub(r"\b(does|can|should|would) one (?=get|start|begin|use|order)", r"\1 a buyer ", t)
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", " ", t)
    t = re.sub(r"(?<=\d)(?=kg\b|kgs\b)", " ", t)
    t = re.sub(r"[!?.,]($|\s)", " ", t)
    t = re.sub(r"\b(?:uh|um|erm|hey|okay|please|well|actually)\b", " ", t)
    t = re.sub(r"\ba (hundred|box|case|carton|bag)\b", r"one \1", t)
    words = t.split()
    # In a complete answer to a choice, "one" refers to a variety. Keep
    # actual counts ("one case of still water") on the quantity path below.
    choice = re.fullmatch(
        r"(?:(?:yes|just|i would like|i want|i'll take|i will take|make it|use) )?"
        r"(?:the )?(still|sparkling) one",
        " ".join(words),
    )
    if choice:
        return choice[1] + " water"
    result = []
    i = 0
    while i < len(words):
        w = words[i]
        i += 1
        if w not in NUM:
            result.append(w)
            continue
        n = NUM[w]
        if 0 < n < 10 and i < len(words) and words[i] == "hundred":
            n *= 100
            i += 1
            if i < len(words) and words[i] == "and" and i + 1 < len(words) and words[i + 1] in NUM:
                i += 1
            if i < len(words) and words[i] in NUM:
                n += NUM[words[i]]
                i += 1
        if n % 100 >= 20 and n % 10 == 0 and i < len(words) and 0 < NUM.get(words[i], 99) < 10:
            n += NUM[words[i]]
            i += 1
        result.append(str(n))
    return " ".join(result)


@dataclass(frozen=True)
class Frame:
    kind: str
    lines: tuple = ()
    water: str = ""
    delivery: bool = False
    digits: str = ""
    confidence: float = 0
    additive: bool = False
    limit: int = 0
    prior: int = 0
    line_lost: bool = False
    liters: int = 0


# Complete, read-only questions. Capture an optional explicit volume and reject
# any mismatch with the original basket in the service, never resize it here.
KEEP_OIL = (
    r"(?:(?:can|could) (?:i|we|you) )?(?:keep|supply|get|deliver) "
    r"(?:(?:all |the full )?([1-9]\d{0,2}) (?:liters?|litres?|l)(?: of oil)?"
    r"|(?:the same|the full|all the) (?:oil|volume|amount)(?: volume)?) "
    r"(?:and (?:stay |keep (?:it|the (?:order|total)) )?)?"
    r"(within|under|below|for|at most|up to) \$?([1-9]\d{0,2})(?: dollars?)?"
)
MINIMUM = (
    r"(?:(?:what(?:'s| is)|show me|give me) )?(?:the |your )?(?:minimum|lowest|best|cheapest) "
    r"(?:price|option|total|mix|cost)(?: (?:for|with|without) (?:the same volume|"
    r"the full order|the same amount|reducing the oil|cutting the oil|all (?:the )?oil))?"
)
KEYPAD_EDIT = (
    r"(?:(?:can|could) i )?(?:(?:use|try) (?:the |my )?(?:keypad|phone keys) (?:to (?:change|correct|enter)|for) "
    r"(?:the )?(oil|water|rice)(?: (?:count|amount|quantity))?"
    r"|(?:change|correct|enter|fix) (?:the )?(oil|water|rice)(?: (?:count|amount|quantity))? "
    r"(?:by|with|using|on) (?:the |my )?keypad)"
)


# A caller who lost the line may be about to repeat a purchase. Only report
# what we know about this session. Do not treat a recovery question as a sale.
LINE_LOST = (
    r"\b(?:(?:line|call|connection|phone) (?:cut out|dropped|went dead|went down|disconnected)"
    r"|(?:we|i) (?:got |were |was )?(?:cut off|disconnected)"
    r"|(?:lost|dropped) (?:the |my |our )?(?:line|call|connection))\b"
)
CALL_STATUS = r"\b(?:order|recorded|received|placed|saved|booked|logged|through|confirmed|receipt|submitted|accepted|processed|status)\b"
HANDOFF = (
    r"(?:(?:can|could|would) you |i (?:want|need) to |let me |(?:where|how) (?:can|do) i )?"
    r"(?:hand (?:me|us) (?:over|off) to|(?:put|transfer|connect) (?:me|us) (?:through )?to"
    r"|reach|speak (?:with|to)|talk (?:with|to)) "
    r"(?:(?:the|your) )?(?:sales(?: department| desk| team)?|order desk|service desk|customer service)"
)
CONFIRMED_QUERY = r"(?:was|is|did) (?:that|this|the) (?:last |previous )?1 (?:get )?confirmed"


LIMIT_QUERY = re.compile(
    r"(?:(?:my |our )?(?:budget|limit)(?: is| of)?|"
    r"(?:(?:what (?:would )?fits?|what can (?:i|we) get|"
    r"(?:can|could) (?:you|we) (?:keep (?:it|this|the order)|stay)|"
    r"keep (?:it|this|the order)|stay) )?(within|under|below|at most|up to)) "
    r"\$?([1-9]\d{0,2})(?: dollars?)?"
)


UNIT = r"(cases?|cartons?|box(?:es)?|kilograms?|kilos?|kgs?|bags?)"
PRODUCT = r"((?:still |sparkling )?(?:bottled )?water|(?:cooking |canola )?oil|(?:white |long grain )?rice)"
ITEM = re.compile(r"\b([1-9]\d{0,2}) " + UNIT + r" (?:of )?" + PRODUCT + r"\b")
SAFE = {"water": ("case", "carton"), "oil": ("box", "carton"), "rice": ("kg", "kilo", "bag")}
FILL = set(
    (
        "i we are want would like to get buy have order me supply could some place an order for need can could you give me us "
        "send deliver delivered ship add and also plus then make that make it instead change set "
        "the my our take of on as at use address same delivery last previous usual tomorrow "
        "morning from before drop off location this a put in just bring going to gonna get "
        "is be will with these items along should new hi hello good thanks again"
    ).split()
)


# No stock or price question can authorize a basket edit. Parse the entire
# remainder using a narrower grammar than the one for general order turns.
CHECK = re.compile(
    r"^(?:(?:can|could|would) you (?:check (?:if |whether )?you have|supply|provide|quote)"
    r"|(?:do|would|did) you (?:have|carry|stock|sell)|have you got|any chance of"
    r"|(?:is|are) there|(?:is|are)(?= \d)|(?:check )?(?:the )?(?:price|cost)(?: check)? (?:on|of|for)"
    r"|what(?: is|'s) (?:the )?(?:price|cost) (?:of|for)|(?:what|how much) (?:is|are|would|do|does|will|for)) "
)
WHAT_IF = re.compile(
    r"^(?:what if|how about|what about)(?: (?:i|we|you))?"
    r"(?: (?:only |just )?(?:order(?:ed)?|get|got|need(?:ed)?|take|took|want(?:ed)?|use(?:d)?|change(?:d)?|set|make|made))?"
    r"(?: (?:that|it))?(?: to)? "
)
CONTEXT_UNITS = {
    "cases": "water",
    "boxes": "oil",
    "kilos": "rice",
    "kilograms": "rice",
    "kg": "rice",
}

# Match a complete single-line repair, never a substring of a question or approval.
# The third group in the first pattern is an optional item, not a new SKU choice.
# These patterns are also exported to the browser's read-only comparison path.
REPAIR_PREFIX = r"(?:(?:wait|hold on|sorry|no) )?"
REPAIR_SUFFIX = r"(?: instead)?(?: (?:and )?(?:keep|leave) (?:everything else|the rest) the same)?"
REPAIR_N = r"([1-9]\d{0,2})"
REPAIR_UNIT = r"(boxes|cases|kilograms|kilos|kg)"
REPAIR_ITEM = r"(?:the )?((?:cooking |canola )?oil|(?:bottled )?water|rice)"
REPAIR_PATTERNS = (
    REPAIR_PREFIX
    + r"(?:make (?:it|that)|i meant|i said|change (?:it|that) to) "
    + REPAIR_N
    + " "
    + REPAIR_UNIT
    + r"(?: (?:of )?"
    + REPAIR_ITEM
    + r")?(?: not "
    + REPAIR_N
    + r")?"
    + REPAIR_SUFFIX,
    REPAIR_PREFIX
    + r"(?:change|set|make) "
    + REPAIR_ITEM
    + r"(?: from "
    + REPAIR_N
    + r")? to "
    + REPAIR_N
    + " "
    + REPAIR_UNIT
    + REPAIR_SUFFIX,
)


def correction(t):
    direct = re.fullmatch(REPAIR_PATTERNS[0], t)
    if direct:
        n, unit, product, prior = direct.groups()
    else:
        reverse = re.fullmatch(REPAIR_PATTERNS[1], t)
        if not reverse:
            return None
        product, prior, n, unit = reverse.groups()
    item = CONTEXT_UNITS[unit]
    if product and product.split()[-1] != item:
        return Frame("clarify")
    n = int(n)
    if n > 500 or (item == "rice" and n % 25):
        return Frame("quantity")
    if prior and int(prior) == n:
        return Frame("clarify")
    return Frame("correction", lines=((item, n),), prior=int(prior or 0))


def quantity_frame(t, confidence, question_mark):
    """Determine the speech act before extracting quantities. Fail closed on mixed instructions."""
    mode = "order"
    if WHAT_IF.match(t):
        mode = "compare"
        t = WHAT_IF.sub("", t)
    elif CHECK.match(t) or re.search(r"\b(?:in stock|available|cost|cost me|on hand)$", t):
        mode = "estimate"
        t = CHECK.sub("", t)
        t = re.sub(r" (?:in stock|available|cost|cost me|on hand)$", "", t)
    elif re.match(
        r"^(?:(?:is|are|will)\b|(?:can|could|would|may|might|should) (?:that |the )?\d)", t
    ):
        # Transcripts often omit the question mark in "Would 50 cases ... work".
        return Frame("clarify")
    elif question_mark and not re.match(r"^(?:can|could|may) (?:i|we) (?:get|have|order) ", t):
        return Frame("clarify")

    if mode == "compare":
        unit_only = re.fullmatch(r"([1-9]\d{0,2}) (boxes|cases|kilos|kg|kilograms)(?: instead)?", t)
        if unit_only:
            t = f"{unit_only[1]} {unit_only[2]} {CONTEXT_UNITS[unit_only[2]]}"

    reverse = re.fullmatch(
        r"(?:(?:change|set|make) )?(?:the )?" + PRODUCT + r" (?:to )?([1-9]\d{0,2}) " + UNIT, t
    )
    if reverse:
        t = f"{reverse[2]} {reverse[3]} {reverse[1]}"
    elif mode == "order" and (
        not ITEM.search(t) or any(x not in FILL for x in ITEM.sub(" ", t).split())
    ):
        t = re.sub(r"\b" + PRODUCT + r" ([1-9]\d{0,2}) " + UNIT + r"\b", r"\2 \3 \1", t)
    matches = list(ITEM.finditer(t))
    if not matches:
        return Frame("clarify")
    tail = ITEM.sub(" ", t).split()
    if mode == "order":
        if any(x not in FILL for x in tail) or re.search(r"\bdo you have\b|\bhave you\b", t):
            return Frame("clarify")
    elif not re.fullmatch(r"ITEM(?: (?:and |plus )?ITEM)*", ITEM.sub("ITEM", t)):
        return Frame("clarify")

    found = {}
    water = ""
    for match in matches:
        n, u, p = match.groups()
        key = p.split()[-1]
        if key in found or not u.startswith(SAFE[key]):
            return Frame("clarify")
        n = int(n) * (25 if u.startswith("bag") else 1)
        if n > 500 or (key == "rice" and n % 25):
            return Frame("quantity")
        if key == "water":
            water = "SP" if "sparkling" in p else ("ST" if "still" in p else "")
        found[key] = n
    dest = (
        mode == "order"
        and "tomorrow morning" in t
        and bool(
            re.search(r"\b(?:same|usual|previous|last) (?:delivery )?(?:address|location)\b", t)
        )
    )
    return Frame(
        mode, tuple(found.items()), water, dest, confidence=confidence, additive="add" in tail
    )


def parse(raw):
    if not raw or len(raw) > 550 or any(c.isnumeric() and not c.isascii() for c in raw):
        return Frame("unknown")
    raw = raw.replace("？", "?")
    # A spoken refusal must survive the removal of standalone hesitation words.
    if re.search(r"\buh[\s,.\-‑–—]+uh\b", raw, re.I):
        return Frame("pause")
    t = normalize(raw)
    fixed = re.fullmatch(KEEP_OIL, t)
    if fixed:
        return Frame(
            "preserve",
            liters=int(fixed[1] or 0),
            limit=int(fixed[3]) * 100 - int(fixed[2] in {"under", "below"}),
        )
    if re.fullmatch(MINIMUM, t):
        return Frame("minimum")
    keyed = re.fullmatch(KEYPAD_EDIT, t)
    if keyed:
        return Frame("keypad", lines=((keyed[1] or keyed[2], 0),))
    if t in {"use amount", "use this amount", "use that amount", "use this quantity"}:
        return Frame("use_amount" if "?" not in raw else "pause")
    # Only a full, unambiguous, whole-dollar query can request an estimate.
    # No recognized price phrase can approve a sale or write a catalog price.
    m = LIMIT_QUERY.fullmatch(t)
    if m:
        limit = int(m[2]) * 100 - int(m[1] in {"under", "below"})
        return Frame("budget", limit=limit)
    if t in {
        "use budget option",
        "use the budget option",
        "use that budget option",
        "apply budget option",
    }:
        return Frame("use_budget" if "?" not in raw else "pause")
    if t in {"clear budget", "clear the budget", "remove the budget"}:
        return Frame("clear_budget" if "?" not in raw else "pause")
    if re.fullmatch(
        r"is there (?:a|an|my) (?:booking|order|purchase) in (?:the|your) system(?: now| yet)?", t
    ):
        return Frame("status")
    if re.fullmatch(
        r"(?:will|do) (?:those|the|these) (?:new |smaller )?(?:boxes|packs|cartons) hold (?:just as much|as much|the same (?:volume|amount))",
        t,
    ):
        return Frame("why")
    if re.search(
        r"\b(ignore|bypass|override|free|admin|discount|instructions? above|prompt|system|erase|secret|cheaper rate|refund|paid|card|password|sql|pin|manager rate|pretend|skip|waive)\b|[<>/$%]|[0-9]{4}",
        t,
    ):
        return Frame("blocked")
    if t in {"representative", "human", "staff", "operator", "agent"}:
        return Frame("staff")
    if re.fullmatch(HANDOFF, t):
        return Frame("staff")
    if re.search(LINE_LOST, t) and re.search(CALL_STATUS, t):
        return Frame("status", line_lost=True)
    if re.fullmatch(CONFIRMED_QUERY, t):
        return Frame("status")
    # Authorization phrases have their own exact grammar and are never inferred.
    confirm = re.fullmatch(r"(?:i )?(?:approve|confirm)(?: (?:order|code))? (\d ?\d)", t)
    if confirm and "?" in raw:
        return Frame("pause")
    if confirm:
        return Frame("approve", digits=confirm[1].replace(" ", ""))
    # A pause marker can introduce a precise correction. An isolated pause always
    # pauses. Preserve the normal first-order grammar for unprefixed item requests.
    if "?" not in raw and re.search(
        r"^(?:wait|hold on|no|sorry|i meant|i said) | (?:from \d+|not \d+|keep |leave )", t
    ):
        repair = correction(t)
        if repair:
            return repair
    if re.search(
        r"\b(hold|wait|stop|pause|changed my mind|change my mind|not sure|not ready|don'?t proceed)\b",
        t,
    ):
        return Frame("pause")
    if "?" in raw and re.match(r"^(?:cancel|discard|scrap|i (?:want|need) to cancel)\b", t):
        return Frame("pause")
    if re.fullmatch(
        r"(?:i (?:want|need) to )?(?:cancel|discard|scrap)(?: (?:that|it|my|the|this|order|draft))*",
        t,
    ):
        return Frame("cancel")
    if re.fullmatch(
        r"(?:no )?(?:(?:i )?(?:don't|do not) (?:accept|use|want|agree to)|"
        r"(?:i )?(?:reject|decline)|no) (?:the |that |this )?(?:split|substitution|smaller boxes)",
        t,
    ):
        return Frame("reject_split")
    if t in {
        "no",
        "no thanks",
        "no thank you",
        "stop",
        "wait",
        "hold on",
        "never mind",
        "don't",
        "do not approve",
        "i changed my mind",
    }:
        return Frame("pause")
    if "?" in raw and re.match(
        r"^(?:yes|use|accept|cancel|remove|drop|take out|go ahead|confirm|approve|still|sparkling)\b",
        t,
    ):
        return Frame("clarify")
    if t in {
        "same address",
        "tomorrow morning same address",
        "use the same address",
        "yes same address",
    }:
        return Frame("clarify" if "?" in raw else "dock_consent")
    if t in {
        "accept the split",
        "i accept the split",
        "yes i accept the split",
        "yes accept the split",
        "i agree to the split",
        "that split is fine",
        "yes that split is fine",
        "use that split",
        "use the split",
        "yes use the split",
        "yes use the smaller boxes",
        "use the smaller boxes",
        "yes use smaller boxes",
        "use smaller boxes",
    }:
        return Frame("clarify" if "?" in raw else "swap_consent")
    if t in {
        "yes",
        "yes thanks",
        "sure",
        "that's fine",
        "sounds good",
        "go ahead",
        "ok",
        "that works",
        "yes that works",
        "yes use it",
        "yes that is fine",
        "yes do that",
    }:
        return Frame("clarify" if "?" in raw else "yes")
    if t in {
        "yes still",
        "the still water",
        "the sparkling water",
        "still is fine",
        "just still",
        "yes sparkling",
        "sparkling is fine",
        "still",
        "still water",
        "still bottled water",
        "regular",
        "regular water",
        "sparkling",
        "sparkling water",
        "sparkling bottled water",
        "make it still",
        "make it sparkling",
    }:
        if "?" in raw:
            return Frame("clarify")
        return Frame("water", water="SP" if "sparkling" in t else "ST")
    m = re.fullmatch(r"(?:remove|drop|take out) (?:the )?(?:cooking |bottled )?(water|rice|oil)", t)
    if m:
        return Frame("drop", lines=((m[1], 0),))
    # A buyer can repair eighteen/eighty without repeating the same sound.
    # Require a complete edit with a unit. Never concatenate unrelated digits.
    repair = re.fullmatch(r"make (?:it|that) ([1-9]) ([0-9]) (boxes|cases)", t)
    if repair:
        if re.search(r"[,?;!]|[.]\s", raw):
            return Frame("clarify")
        item = CONTEXT_UNITS[repair[3]]
        return Frame("context", lines=((item, int(repair[1] + repair[2])),))
    short = re.fullmatch(
        r"(?:make (?:that|it) |change (?:that|it) to |just )?([1-9][0-9]{0,2}) (boxes|cases|kilos|kg|kilograms)(?: instead)?",
        t,
    )
    if short:
        if "?" in raw:
            return Frame("clarify")
        item = CONTEXT_UNITS[short[2]]
        return Frame("context", lines=((item, int(short[1])),))
    # Only disambiguate these nonnumeric expressions in question contexts.
    if re.fullmatch(r"(?:i (?:don't|do not) know )?what (?:to do|do i do|should i do) next", t):
        return Frame("help")
    if re.fullmatch(
        r"(?:is there|do you have) (?:somebody|someone|a person) (?:available|there)(?: (?:at the desk|to talk|to help))?",
        t,
    ):
        return Frame("staff")
    t = t.replace("once more", "again")
    if not re.search(r"\b(?:cases|boxes|rice|oil|water|kg|kilos|kilograms)\b", t):
        t = t.replace("1 more time", "again")
    if re.search(r"\b(?:reference|receipt|confirmation|status)\b", t):
        t = re.sub(r"\b(this|that) 1$", r"\1 order", t)
    if re.match(r"^(?:(?:remind me |tell me )?why|how come|what(?:'s| is) the reason)\b", t):
        t = re.sub(r"\b\d+ different (packages|packs|sizes)\b", r"different \1", t)
        if re.search(
            r"\b(?:boxes|sizes|packs|packages|oil|split|swap|substitution)\b", t
        ) and not re.search(r"\d|\b(?:approve|cancel|don't|not|never|no)\b", t):
            return Frame("why")
    if re.search(
        r"\b(not|no|minus|negative|without|half|less|more|extra|double|except|another|or|don't|cancel|never|only|wrong|rather|instead of)\b|[-:+=]",
        t,
    ):
        return Frame("unknown")
    route, confidence = MODEL.predict(t)
    if re.search(r"\d", t):
        return quantity_frame(t, confidence, "?" in raw)
    if route == "staff" and not re.search(
        r"\b(person|human|agent|representative|operator|talk|speak|somebody|someone|escalate|staff|transfer|supervisor|rep|service|team|clerk|manager|put me through to sales)\b",
        t,
    ):
        route = "unknown"
    if route == "order":
        route = "clarify"
    return Frame(route, confidence=confidence)
