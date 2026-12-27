"""Offline checks for the first integrated packet. No solvers, CI runners or network."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def read(name):
    def unique(entries):
        obj = dict(entries)
        if len(obj) != len(entries):
            raise ValueError("duplicate key")
        return obj

    return json.loads((V / name).read_bytes(), object_pairs_hook=unique)


def check(cond, part):
    if not cond:
        raise ValueError(part)


def structural():
    source = read("v299/summary.json")
    a, b = map(read, ("v321/composite.json", "v321/matrix.json"))
    check(
        a["previous"] == source["now"] and b["previous"] == a["current"],
        "translation chain",
    )
    check(
        a["current"] == read("v315/results.json")["tools"][0]
        and b["current"] == read("v322/results.json")["tools"][0],
        "build identity",
    )
    c = read("v321/shell.json")
    check(
        c["previous"] == b["current"]
        and c["current"]
        == "490a1491b484718862da4b82ee1d3188f654c393591c9418fcc573a0376a0997",
        "integrated shell",
    )
    for record in (a, b, c):
        check(
            source["solver"] == record["solver"] and record["total"] == source["all"],
            "scope",
        )
        check(record["delta"] == {"changed_arm": 0}, "byte identity")
        d = record["details"]
        for section in ("arm-plain", "arm-composite", "sites-artifact", "sites-cache"):
            check(
                all(k.split("-")[0] == k.split("-")[1] for k in d[section]),
                "unchanged positions",
            )
        check(
            d["sites-artifact"]
            == {"all-all": 673, "missing-missing": 69, "rejected-rejected": 83},
            "mapping",
        )
        x = d["after-artifact"]
        check(
            x == d["before-artifact"] == a["details"]["after-artifact"],
            "stage equality",
        )
        check(
            [
                x[k]
                for k in (
                    "total",
                    "complete",
                    "all_refs",
                    "no_symbolic_sites",
                    "no_expression_diag",
                )
            ]
            == [272, 219, 200, 178, 103],
            "subsets",
        )
        check(
            d["before-roles"] == d["after-roles"]
            and sum(d["after-roles"].values()) == 272
            and d["after-roles"]["receive+save/complete"] == 79,
            "roles",
        )
        check(record["missing"] == read("v303/summary.json")["missing"], "residuals")
    print("fixed structural assessments and compiler identities OK", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extended",
        action="store_true",
        help="regenerate all job condition predictions and compare 107,520 rows",
    )
    args = parser.parse_args()
    structural()
    subprocess.run(
        [
            sys.executable,
            "-B",
            V.parents[1] / "examples/receipt-receiver/run.py",
            "--check-inputs",
        ],
        cwd=V.parents[1],
        check=True,
    )
    series = subprocess.check_output([sys.executable, "-B", V / "v333/count333.py"])
    check(series == (V / "v333/counts.json").read_bytes(), "independent counts")
    print("v333/count333 OK", flush=True)
    history = subprocess.check_output([sys.executable, "-B", V / "v343/audit343.py"])
    check(json.loads(history) == read("v343/results.json"), "projected observations")
    print("v343/audit343 OK", flush=True)
    for label, filename in (("predict", "predictions"), ("score", "results")):
        actual = subprocess.check_output(
            [sys.executable, "-B", V / f"v363/{label}363.py"]
        )
        check(actual == (V / f"v363/{filename}.json").read_bytes(), label)
        print(f"v363/{label}363 OK", flush=True)
    for cmd, record in (
        ("v365/cut365", "v365/results.json"),
        ("v365/obligations365", "v365/extra-results.json"),
        ("v368/recount368", "v368/compared.json"),
        ("v369/states369", "v369/states.json"),
        ("v369/check369", "v369/comparison.json"),
        ("v379/paths379", "v379/views.json"),
    ):
        actual = subprocess.check_output([sys.executable, "-B", V / (cmd + ".py")])
        check(actual == (V / record).read_bytes(), record)
        print(cmd, "OK", flush=True)
    base, latest = read("v354/original.json"), read("v371/totals.json")
    check(
        latest
        == {
            **base,
            "previous": base["current"],
            "current": "b1d9a25214054869274157f1d74c88dd7b7cda70c9ef266b852ad709b2a72281",
            "delta": {"changed_arm": 0},
        },
        "scheduling translation",
    )
    check(
        read("v374/totals.json")
        == {
            **latest,
            "previous": latest["current"],
            "current": "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020",
        },
        "revised coverage",
    )
    previous = read("v374/totals.json")
    check(
        read("v383/totals.json")
        == {
            **previous,
            "previous": previous["current"],
            "current": "4050f8e22c8b9333c9335644e8eeffe1574a05310ea807a24469921fb752e1f5",
        },
        "composite coverage",
    )
    for key in (
        "v310/check310",
        "v310/cross310.rb",
        "v311/check311",
        "v312/pack312",
        "v314/finite314",
        "v318/compare318",
        "v319/audit319",
        "v320/check320",
        "v320/cross320.rb",
        "v322/summary322",
        "v323/strict323",
        "v324/check324",
        "v325/check325",
        "v326/auxiliary326",
        "v327/replay327",
        "v328/recount328",
        "v331/check331",
        "v332/summarize332",
        "v332/test332",
        "v332/final332",
        "v334/probe334",
        "v335/check335",
        "v336/recount336",
        "v337/check337",
        "v338/recount338",
        "v339/check339",
        "v340/recount340",
        "v341/check341",
        "v342/steps342",
        "v344/observe344",
        "v345/sender345",
        "v346/parallel346",
        "v347/recount347",
        "v348/audit348",
        "v350/replay350",
        "v351/gaps351",
        "v353/public353",
        "v354/check354",
        "v355/replay355",
        "v356/design356",
        "v356/compare356",
        "v356/check356",
        "v357/test357",
        "v357/recount357",
        "v358/threshold358",
        "v359/check359",
        "v360/test360",
        "v361/waits361",
        "v361/trace361",
        "v362/constants362",
        "v362/check362",
        "v364/expand364",
        "v366/test366",
        "v367/replay367",
        "v368/contrast368",
        "v370/check370",
        "v372/verify372",
        "v373/contracts373",
        "v373/retest373",
        "v374/recheck374",
        "v376/test376",
        "v377/test377",
        "v378/check378",
        "v380/explicit380",
        "v381/dirs381",
        "v382/panel382",
        "v383/local383",
        "v385/tolerate385",
        "v385/recount385",
        "v380/compare380",
        "v386/test386",
        "v387/report387",
        "v388/check388",
        "v388/test388",
        "v389/review389",
        "v390/check390",
        "v391/ends391",
        "v392/review392",
        "v393/review393",
        "v394/report394",
        "v395/review395",
        "v396/layout396",
        "v397/test397",
        "v399/joint399",
        "v400/check400",
        "v403/review403",
        "v404/review404",
        "v405/review405",
        "v406/check406",
        "v407/report407",
        "v408/report408",
        "v409/check409",
        "v409/count409",
        "v410/select410",
        "v410/test410",
        "v411/trial411",
        "v412/verify412",
        "v413/trial413",
        "v414/replay414",
        "v414/view414",
        "v415/compare415",
        "v416/report416",
        "v417/paired417",
        "v418/compare418",
        "v419/check419",
        "v420/report420",
        "v421/repeat421",
        "v422/check422",
        "v423/report423",
        "v424/report424",
        "v425/register425",
        "v425/audit425",
        "v426/review426",
        "v427/replay427",
        "v429/audit429",
        "v430/join430",
        "v431/check431",
        "v432/check432",
        "v433/trial433",
        "v434/check434",
        "v435/audit435",
        "v436/check436",
        "v437/branches437",
        "v437/view437",
        "v438/check438",
        "v442/check442",
        "v443/check443",
        "v444/score444",
        "v445/check445",
        "v446/check446",
        "v447/report447",
        "v448/failure448",
        "v449/refine449",
        "v440/post440",
        "v441/post441",
        "v450/proof450",
        "v451/deltas451",
        "v452/check452",
        "v453/check453",
        "v454/restrict454",
        "v455/exact455",
        "v456/cli456",
        "v457/check457",
        "v459/scale459",
        "v460/alternative460",
        "v461/check461",
        "v463/audit463",
        "v464/check464",
        "v466/branches466",
        "v466/view466",
        "v467/report467",
        "v468/test468",
        "v470/archive470",
        "v473/archive473",
        "v474/review474",
        "v471/test471",
        "v472/recount472",
        "v475/test475",
        "v476/check476",
        "v478/count478",
        "v479/summary479",
        "v481/test481",
        "v482/test482",
        "v483/pairs483",
        "v484/audit484",
        "v487/design487",
        "v488/review488",
        "v489/test489",
        "v489/lift489",
        "v477/run477",
        "v480/primary480",
        "v480/paths480",
        "v490/archive490",
        "v490/compare490",
        "v491/check491",
        "v492/check492",
        "v493/diff493",
        "v494/trial494",
        "v495/check495",
        "v497/recount497",
        "v498/inventory498",
        "v499/contrasts499",
        "v500/responses500",
        "v501/paths501",
        "v501/view501",
        "v502/subset502",
        "v504/test504",
        "v505/count505",
        "v506/link506",
        "v507/check507",
        "v508/initial508",
        "v509/same509",
        "v510/paths510",
        "v511/compare511",
        "v512/cache512",
        "v512/compare512",
        "v513/cli513",
        "v514/reorder514",
        "v515/order515",
        "v516/cross516",
        "v518/swap518",
        "v519/recover519",
        "v520/initial520",
        "v521/test521",
        "v521/filter521",
        "v522/retry522",
        "v523/enumerate523",
        "v524/control524",
        "v525/matched525",
        "v526/repeat526",
        "v527/remaining527",
        "v528/paired528",
        "v529/inverse529",
        "v530/paired530",
        "v531/verify531",
        "v531/test531",
        "v531/alternatives531",
        "v532/verify532",
        "v532/test532",
        "v532/test_review532",
        "v533/check533",
        "v533/test533",
        "v534/check534",
        "v536/verify536",
        "v538/audit538",
        "v538/projection538",
        "v539/score539",
        "v539/test539",
        "v539/witness539",
        "v539/matched539",
        "v540/check540",
        "v541/audit541",
        "v542/audit542",
        "v543/check543",
        "v544/check544",
        "v545/audit545",
        "v545/test545",
        "v547/audit547",
        "v548/audit548",
        "v549/check549",
        "v550/check550",
        "v551/audit551",
        "v552/check552",
        "v554/check554",
        "v555/check555",
        "v556/verify556",
        "v557/check557",
        "v558/check558",
        "v558/order558",
        "v559/check559",
        "v560/check560",
        "v561/check561",
        "v562/check562",
        "v562/prefix562",
        "v563/check563",
        "v564/check564",
        "v565/check565",
        "v566/compare566",
        "v566/hosted566",
        "v566/measure566",
        "v566/release566",
        "v567/partial567",
        "v568/check568",
        "v570/check570",
        "v571/check571",
        "v572/check572",
        "v573/check573",
        "v574/check574",
        "v575/check575",
        "v576/proofs576",
        "v577/check577",
        "v401/test401",
        "v401/project401",
        "v401/audit401",
        "v398/package398",
        *(("v375/run375", "v380/run380") if args.extended else ()),
    ):
        cmd = (
            ["ruby", V / key]
            if key.endswith(".rb")
            else [sys.executable, "-B", V / (key + ".py")]
        )
        if key == "v453/check453":
            cmd.extend(["--view", V / "v453/after.json", "--strict-ui"])
        if key == "v490/compare490":
            cmd.append("--larger")
        if key == "v435/audit435":
            cmd.append("--check")
        subprocess.run(cmd, cwd=V.parents[1], check=True, stdout=subprocess.DEVNULL)
        print(key, "OK", flush=True)
    for key, file in [
        ("v458/predict458", "v458/expected.json"),
        ("v462/recount462", "v462/measured.json"),
        ("v485/finite485", "v485/results.json"),
        ("v485/deferred485", "v485/deferred.json"),
        ("v496/check496", "v496/results.json"),
        ("v503/check503", "v503/results.json"),
        ("v524/paired524", "v524/paired.tsv"),
    ]:
        payload = subprocess.check_output(
            [sys.executable, "-B", V / (key + ".py")], cwd=V.parents[1]
        )
        if payload != (V / file).read_bytes():
            raise ValueError(key)
        print(key, "OK", flush=True)
    if args.extended:
        for number, script, target in (
            (386, "predict386", "predictions"),
            (386, "audit386", "results"),
            (397, "compare397", "predictions"),
            (397, "reconcile397", "results"),
        ):
            folder = V / f"v{number}"
            actual = subprocess.check_output(
                [sys.executable, "-B", folder / (script + ".py")]
            )
            check(actual == (folder / (target + ".json")).read_bytes(), script)
            print(f"v{number}/{script} OK", flush=True)


if __name__ == "__main__":
    main()
