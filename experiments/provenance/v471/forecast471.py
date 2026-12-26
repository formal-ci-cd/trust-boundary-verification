"""Reuse v468 sender graphs only. Exactly one receiver is eligible in either outcome."""

from inputs471 import TOTAL, at, index, old
from forecast468 import sender


def predict(base, reader, token):
    index(base, reader, token)
    dag, modes, split, fixed, allow, _ = old.at(base)
    graph = sender(dag, modes, split, fixed, allow)
    write_status = "S" if reader == "SFwr" else "F"
    restored = write = gain = False
    body = []
    for job, (saved, sent) in zip(old.JOBS, graph, strict=True):
        restored |= bool(sent)
        write |= write_status in sent
        gain |= write_status in sent and (job in "ac" or token == "u")
        # The same fork decision applies to all continuations from a given initial state.
        writers = (False,) if job in "ac" else (True,) if token == "1" else (False, True)
        common = [False, False]
        for phase, points in enumerate((saved, [(s,) for s in sent])):
            profile = set()
            for writer in writers:
                initial = 0
                for point in points:
                    mask = 0
                    for status in point:
                        if status == "X":
                            mask |= 4
                        else:
                            mask |= 1 if status == write_status and not writer else 2
                            if fixed == "0":
                                mask |= 4
                    profile.add(mask)
                    initial |= mask
                common[phase] |= (initial & 3) == 3
            body.extend(i in profile for i in range(8))
        body.extend(common)
    return "".join("1" if b else "0" for b in (restored, write, gain, *body))


def forecasts(start=0, stop=TOTAL):
    if not 0 <= start <= stop <= TOTAL:
        raise ValueError((start, stop))
    for i in range(start, stop):
        yield i, predict(*at(i))


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        sys.exit("usage: forecast471.py START STOP   (0-based, STOP excluded)")
    for i, bits in forecasts(int(sys.argv[1]), int(sys.argv[2])):
        print(i, bits)
