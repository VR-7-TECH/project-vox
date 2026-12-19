"""Optional, local-only English dictation for practice. No authorization grammar."""

from array import array
from threading import Lock

SAMPLE_RATE = 16000
MAX_BYTES = 2 * SAMPLE_RATE * 15
MIN_BYTES = 2 * SAMPLE_RATE // 4

# Constrained recognition intentionally excludes keypad digits and approval.
# The browser always displays a proposed transcript for review before Send.
GRAMMAR = """#JSGF V1.0;
grammar wholesale;
<single> = one | two | three | four | five | six | seven | eight | nine;
<small> = <single> | ten | eleven | twelve | thirteen | fourteen | fifteen | sixteen | seventeen | eighteen | nineteen;
<tens> = twenty | thirty | forty | fifty | sixty | seventy | eighty | ninety;
<pair> = <small> | <tens> [<single>];
<qty> = <pair> | (a | one | two | three | four | five) hundred [[and] <pair>];
<water> = (case | cases) [of] [still | sparkling] [bottled] water;
<oil> = (box | boxes) [of] [cooking | canola] oil;
<rice> = (bag | bags | kilograms | kilos) [of] [long grain | white] rice;
<line> = <qty> (<water> | <oil> | <rice>);
<items> = <line> [[and] <line>] [[and] <line>];
<address> = [delivered] tomorrow morning [use the same [delivery] address [as my previous order]];
<order> = [i need | we need | order | i would like] <items> [<address>];
<edit> = (change [the] (water | oil | rice) to | make (it | that)) <qty> (boxes | cases | kilos | kilograms);
<correction> = (wait | sorry | hold on) (make (that | it) | i meant) <qty> (boxes [of oil] | cases [of water] | kilos [of rice]) [instead] [keep everything else the same];
<inquiry> = (do you have | how much for) <line> | what if [i ordered] <line> | what if i changed [the] oil to <qty> boxes;
<question> = check stock | order status | representative | explain the split | help | read that back | review [the order] | what is my total | when is the delivery;
<choice> = (still | sparkling) [water] | accept the split | yes | no | wait | same address | remove [the] (water | rice | oil);
<amount> = <pair> | <single> hundred [[and] <pair>];
<budget> = (my budget is | what fits within | what fits under) <amount> [dollars] | use budget option | clear budget;
public <turn> = [please] (<order> | <question> | <choice> | <edit> | <correction> | <inquiry> | <budget>) [please];
"""


def low_contrast(pcm: bytes):
    """Flag a narrow loud-to-quiet range. Heuristic, not measured acoustic SNR."""
    samples = array("h", pcm)
    frames = sorted(
        sum(x * x for x in samples[n : n + 320]) for n in range(0, len(samples) - 319, 320)
    )
    if not frames:
        return True
    # Compare 95th and 10th percentile energy over 20 ms. Warn below ~23 dB.
    return frames[len(frames) * 95 // 100] < 200 * (1 + frames[len(frames) // 10])


class Recognizer:
    def __init__(self):
        from pocketsphinx import Decoder

        self.lock = Lock()
        self.decoder = Decoder(lm=None, loglevel="ERROR", samprate=SAMPLE_RATE)
        self.decoder.add_jsgf_string("vox", GRAMMAR)
        self.decoder.activate_search("vox")

    def transcribe(self, pcm: bytes):
        if len(pcm) % 2 or not MIN_BYTES <= len(pcm) <= MAX_BYTES:
            raise ValueError("Invalid PCM length")
        # Avoid fabricating a phrase for silence and DC offsets.
        samples = array("h", pcm)
        if max(samples) - min(samples) < 550:
            return ""
        with self.lock:
            dec = self.decoder
            dec.start_utt()
            try:
                dec.process_raw(pcm, False, True)
            finally:
                dec.end_utt()
            hyp = dec.hyp()
            return hyp.hypstr.strip() if hyp else ""
