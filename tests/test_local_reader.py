"""The local reader against a stand-in model server: cut-off answers, a refused row, a restart."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from test_mcp import QUOTE, SECOND, row

from parallax import local_reader as lr
from parallax import project as pj


def second(quote=SECOND):
    return row(0, value="101.7", quote=quote, unc="", uncertainty_printed="", topic="heat_capacity",
               unit="J/(mol K)", phases=["LuPO4"], system="Lu-O-P")


@pytest.fixture
def server():
    """Answers in the order given; keeps every request it got."""
    state = {"replies": [], "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            state["requests"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            text, reason = state["replies"].pop(0)
            body = json.dumps({"choices": [{"message": {"content": text}, "finish_reason": reason}],
                               "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/v1"
    yield state
    httpd.shutdown()


def job(project, tmp_path, reader="A"):
    return lr.make_job(pj.Extraction(project), "T001", reader, tmp_path / f"job_{reader}")


def test_job_reads_its_own_pdf_copy(project, tmp_path):
    folder = job(project, tmp_path)
    pk = lr.open_job(folder)
    assert pk.pdf == folder / "papers" / "Test_2001_Planted.pdf" and pk.pdf.exists()
    assert "Copy exactly" in (folder / "PROMPT.md").read_text(encoding="utf-8")
    assert QUOTE in " ".join(pj.page_text(pk, 1).split())
    with pytest.raises(pj.ProjectError, match="not empty"):
        lr.make_job(pj.Extraction(project), "T001", "A", folder)


def test_cut_off_answer_refused_row_and_restart(project, tmp_path, server):
    folder = job(project, tmp_path)
    wrong = second(quote="a sentence the page does not print")
    server["replies"] = [
        # cut off in the middle of the second row: the first is kept, the half line dropped
        (json.dumps(row(0)) + "\n" + json.dumps(wrong)[:40], "length"),
        (json.dumps(wrong) + "\nEND OF PAGE\n", "stop"),
        # the checker refuses row 2 (its quote is not on the page); the fix round gets the right one
        (json.dumps({**second(), "row": 2}) + "\nEND OF PAGE", "stop"),
    ]
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"))
    assert out["rows"] == 2 and out["errors"] == 0 and out["pages_not_closed"] == [], out
    assert out["usage"] == {"calls": 3, "prompt_tokens": 300, "completion_tokens": 30}

    pk = lr.open_job(folder)
    rows = pj._jsonl(pk.output)
    assert [r["row"] for r in rows] == [1, 2] and rows[1]["quote"] == SECOND
    assert pj.viewed_pages(pk) == {1}

    first, cont, fix = server["requests"]
    assert first["messages"][0]["role"] == "system" and "Copy exactly" in first["messages"][0]["content"]
    assert first["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    # the continuation shows the model only its whole lines
    assert cont["messages"][2]["content"] == json.dumps(row(0)) + "\n"
    assert "line 2:" in fix["messages"][-1]["content"]

    # a second run finds the page done and asks the model nothing
    again = lr.read_job(folder, lr.Model(server["url"], "stand-in"))
    assert again["rows"] == 2 and len(server["requests"]) == 3
    with pytest.raises(pj.ProjectError, match="one reading is one model"):
        lr.read_job(folder, lr.Model(server["url"], "another"))


def test_row_left_wrong_is_counted_not_hidden(project, tmp_path, server):
    folder = job(project, tmp_path)
    wrong = second(quote="a sentence the page does not print")
    server["replies"] = [(json.dumps(wrong) + "\nnot a row\nEND OF PAGE", "stop"),
                         ("END OF PAGE", "stop")]  # the model offers no correction
    out = lr.read_job(folder, lr.Model(server["url"], "stand-in"))
    assert out["rows"] == 1 and out["errors"] == 1 and out["not_json_lines"] == 1
    log = json.loads((folder / "local_reader.json").read_text(encoding="utf-8"))
    assert log["pages"]["1"]["errors_left"] == 1 and log["pages"]["1"]["not_json"] == ["not a row"]


def test_scout_job_gets_the_scout_prompt(project, tmp_path):
    folder = job(project, tmp_path, "S")
    assert (folder / "PROMPT.md").read_bytes() == (pj.SCOUT_PROFILE / "PROMPT.md").read_bytes()
    assert lr.open_job(folder).meta["reader"] == "S"
