"""Evaluation harness, run inside a container with no network.

    python3 -m eval.harness load              # write the evaluation data into InfluxDB
    python3 -m eval.harness list              # print the question ids
    python3 -m eval.harness ask <id> <out>    # ask one question, write the result as JSON

Environment: COACH_EVAL_INFLUX (unix:///...), COACH_EVAL_LLAMA (socket
path), COACH_EVAL_ADMIN_PASSWORD (load only), COACH_EVAL_READ_PASSWORD.
"""
import json
import os
import sys
import tempfile

from coach import agent, influx, tools
from eval import evaldata, questions


def _tools(log_path):
    r = influx.InfluxReader(os.environ["COACH_EVAL_INFLUX"], "reader", os.environ["COACH_EVAL_READ_PASSWORD"])
    return tools.Tools(r, tz="Europe/Berlin", manual_log=log_path, today=evaldata.TODAY)


def main(argv):
    lines, log = evaldata.generate()
    tmp = tempfile.mkdtemp()
    log_path = os.path.join(tmp, "log.jsonl")
    with open(log_path, "w", encoding="utf-8") as f:
        f.writelines(json.dumps(e) + "\n" for e in log)

    if argv[0] == "load":
        import base64
        sock = os.environ["COACH_EVAL_INFLUX"][len("unix://"):]
        conn = influx._UnixHTTPConnection(sock, 30)
        token = base64.b64encode(f"admin:{os.environ['COACH_EVAL_ADMIN_PASSWORD']}".encode()).decode()
        conn.request("POST", "/write?db=GarminStats&precision=s", body="\n".join(lines).encode(),
                     headers={"Authorization": f"Basic {token}"})
        status = conn.getresponse().status
        print("loaded" if status == 204 else f"load failed: HTTP {status}")
        return 0 if status == 204 else 1

    t = _tools(log_path)
    qs = {q[0]: q for q in questions.build(t)}
    if argv[0] == "list":
        print(" ".join(qs))
        return 0

    if argv[0] == "rescore":       # re-check saved answers with the current checks
        from coach.agent import dated_question, unsupported_numbers
        for name in sorted(os.listdir(argv[1])):
            if not name.endswith(".json"):
                continue
            path = os.path.join(argv[1], name)
            with open(path, encoding="utf-8") as f:
                res = json.load(f)
            results = [agent.compact(tools.call(t, s["tool"], s["arguments"] or "{}")) for s in res["steps"]]
            ok, why = qs[res["id"]][2](res["answer"])
            bad = unsupported_numbers(res["answer"], results + [dated_question(res["question"], evaldata.TODAY)])
            res.update({"check_passed": ok, "check": why, "unsupported_numbers": bad,
                        "passed": ok and not bad, "rescored": True})
            with open(path, "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
        return 0

    llama = agent.Llama(os.environ["COACH_EVAL_LLAMA"])
    model = os.environ.get("COACH_EVAL_MODEL")
    cache = agent.prefix_cache_name(model) if model else None
    if argv[0] == "prime":
        llama.prime(cache)
        print("primed", cache)
        return 0

    qid, out = argv[1], argv[2]
    _, text, check = qs[qid]
    res = agent.ask(text, t, llama, today=evaldata.TODAY, prefix_cache=cache)
    ok, why = check(res["answer"])
    res.update({"id": qid, "check_passed": ok, "check": why,
                "passed": ok and not res["unsupported_numbers"]})
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(f"{qid}: {'PASS' if res['passed'] else 'FAIL'} {res['seconds']} s, {len(res['steps'])} tool calls, "
          f"check {why}, unsupported {res['unsupported_numbers']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
