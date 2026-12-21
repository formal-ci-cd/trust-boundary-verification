"""Adapt the pinned selector harness, without changing either upstream function."""

from pathlib import Path
import hashlib, sys

source = (Path(__file__).resolve().parents[1] / "v122/select.cjs").read_bytes()
if (
    hashlib.sha256(source).hexdigest()
    != "91eb8c5bb90a5eb0cfd2cec1116cc092a0403c356d01b0afdc0292a9ddb9eb4e"
):
    raise ValueError("pinned test adapter")
code = (
    source.decode()
    .replace(
        "648f7fe7d6b70cb237cf73d06a901983e12cd0663ac44fbfc7c33d6f2e6623c4",
        "192311ca3badd91404f1fce2c0291b174814cff05db83793ec1173d8da35d3a8",
    )
    .replace("(out|other)", "(dist|vendor)")
    .replace(
        "const record={};",
        """if (x.removed) {
      assert.equal(key,'h000');
      fs.unlinkSync(path.join(wd,'dist/a.txt'));
      assert.deepStrictEqual(fs.readdirSync('dist'),[]);
    }
    const record={};""",
    )
)
with Path(sys.argv[1]).open("x") as f:
    f.write(code)
