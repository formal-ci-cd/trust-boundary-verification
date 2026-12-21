"""Only fresh, total instrument variables may be dropped from the model comparison."""

from cross174 import need, project

FRESH = """  choose_upload_filtered_j0_0 : boolean;
  upload_filtered_j0_0 : boolean;
  init(upload_filtered_j0_0) := FALSE;
  next(upload_filtered_j0_0) := case
    (actor = 1) : choose_upload_filtered_j0_0;
    TRUE : upload_filtered_j0_0;
  esac;
"""


def test_projection():
    base = "  original : boolean;\n"
    need(project(base + FRESH) == (base, 1), "extension")
    need(project(base) == (base, 0), "none")
    for change in [
        FRESH + "TRANS !upload_filtered_j0_0\n",
        FRESH + "TRANS !choose_upload_filtered_j0_0\n",
        FRESH.replace(" := FALSE;", " := TRUE;"),
        FRESH.replace("TRUE : upload_filtered_j0_0;", "FALSE : upload_filtered_j0_0;"),
        FRESH.replace("actor = 1", "case a : b; esac"),
        FRESH + FRESH,
    ]:
        try:
            project(base + change)
        except ValueError:
            continue
        raise ValueError("unchecked extension")
    print("6 rejected, 2 accepted")


if __name__ == "__main__":
    test_projection()
