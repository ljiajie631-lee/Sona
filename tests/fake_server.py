"""An isolated JSONL protocol peer. No tools, sockets, accounts or desktop access."""
import sys
import json


def emit(**data):
    print(json.dumps(data), flush=True)


def notify(method, **params):
    emit(method=method, params={"threadId": "t", **params})


turn = 0
initialized = False
saved = None
attempts = 0
for line in sys.stdin.buffer:
    req = json.loads(line)
    if "method" not in req:
        assert req.get("error", {}).get("code") == -32601
        continue
    m = req["method"]
    p = req.get("params", {})
    if m == "initialized":
        initialized = True
        continue
    i = req["id"]
    if m == "initialize":
        emit(id=i, result={})
    elif m == "mcpServerStatus/list":
        assert initialized
        data = [{"name": "test", "tools": {"unexpected": {}}}] if "tools" in sys.argv else []
        emit(id=i, result={"data": data, "nextCursor": None})
    elif m == "thread/start":
        assert initialized and p["sandbox"] == "read-only" and p["ephemeral"]
        assert p["approvalPolicy"] == "never"
        emit(id=i, result={"thread": {"id": "t", "ephemeral": True},
                           "sandbox": {"type": "readOnly"}, "approvalPolicy": "never"})
    elif m == "turn/start":
        assert p["threadId"] == "t"
        turn += 1
        tid = str(turn)
        prompt = p["input"][0]["text"]
        if "outputSchema" in p:
            # Scripted reply only. The fake peer never performs image recognition.
            import base64
            assert len(p["input"]) == 2 and p["input"][1]["type"] == "image"
            header, encoded = p["input"][1]["url"].split(",", 1)
            assert header == "data:image/jpeg;base64"
            assert base64.b64decode(encoded, validate=True).startswith(b"\xff\xd8")
            assert p["outputSchema"]["additionalProperties"] is False
            assert set(p["outputSchema"]["required"]) == {"action", "code", "target", "x", "y"}
            assert "PRIVATE_DRAFT" not in prompt
            assert "SONA-2048" not in prompt
            prompt = sys.argv[1] if len(sys.argv) > 1 else "trial"
        if prompt == "no-ack":
            continue
        if prompt == "crash":
            sys.exit(2)
        if prompt == "reject":
            emit(id=i, error={"code": -1, "message": "test refusal"})
            continue
        if prompt == "bad":
            print("{", flush=True)
            continue
        if prompt == "early":
            notify("turn/started", turn={"id": "stale"})
            notify("turn/completed", turn={"id": "stale", "status": "completed"})
            notify("item/agentMessage/delta", turnId=tid, itemId="x", delta="early")
        emit(id=i, result={"turn": {"id": tid}})
        notify("turn/started", turn={"id": tid})
        if prompt == "unexpected-item":
            notify("item/started", turnId=tid, item={"id": "t1", "type": "commandExecution"})
            continue
        if prompt == "approval":
            emit(id=99, method="item/commandExecution/requestApproval",
                 params={"threadId": "t", "turnId": tid})
            continue
        if prompt == "commentary":
            answer = '{"action":"fill","code":"SONA-2048","target":"field","x":171,"y":85}'
            notify("item/completed", turnId=tid,
                   item={"id": "x", "type": "agentMessage", "phase": "commentary", "text": answer})
            notify("turn/completed", turn={"id": tid, "status": "completed"})
            continue
        if prompt == "stale-plan":
            stale = '{"action":"fill","code":"SONA-2048","target":"field","x":171,"y":85}'
            notify("item/completed", turnId="stale",
                   item={"id": "s", "type": "agentMessage", "text": stale})
            notify("turn/completed", turn={"id": "stale", "status": "completed"})
            answer = '{"action":"none","code":"SONA-2048","target":"none","x":0,"y":0}'
            notify("item/completed", turnId=tid,
                   item={"id": "x", "type": "agentMessage", "text": answer})
            notify("turn/completed", turn={"id": tid, "status": "completed"})
            continue
        notify("item/agentMessage/delta", turnId="old", itemId="x", delta="wrong")
        notify("item/agentMessage/delta", turnId=tid, itemId="x", delta="第一")
        notify("item/agentMessage/delta", turnId=tid, itemId="x", delta="段")
        if prompt in ("hold", "ignore-interrupt", "race", "drop", "late-plan") or prompt.startswith("hold\n"):
            continue
        if prompt == "retry":
            attempts += 1
        if prompt == "partial":
            notify("turn/completed", turn={"id": tid, "status": "completed"})
            continue
        if prompt == "fail" or (prompt == "retry" and attempts == 1):
            notify("turn/completed", turn={"id": tid, "status": "failed",
                                           "error": {"message": "test failure"}})
            continue
        answer = "测试回显：" + prompt if "北京" in prompt else "最终文字"
        if prompt in ("trial", "unsafe", "wrong", "outside", "wrong-target", "margin", "none-action"):
            plan = {"action": "fill" if turn == 1 else "verify", "code": "SONA-2048",
                    "target": "field" if turn == 1 else "button", "x": 171,
                    "y": 85 if turn == 1 else 152}
            if prompt == "unsafe":
                plan["extra"] = "do not execute"
            if prompt == "wrong":
                plan["code"] = "SONA-1234"
            if prompt == "outside":
                plan["x"] = 342
            if prompt == "wrong-target":
                plan["y"] = 152 if turn == 1 else 85
            if prompt == "margin":
                plan["x"] = 10
                plan["y"] = 35 if turn == 1 else 144
            if prompt == "none-action":
                plan["action"] = "none"
                plan["target"] = "none"
            answer = json.dumps(plan)
        elif prompt == "malformed":
            answer = "请点击核对测试码"
        elif prompt == "duplicate-key":
            answer = '{"action":"fill","action":"fill","code":"SONA-2048","target":"field","x":171,"y":85}'
        elif prompt == "bool-coord":
            answer = '{"action":"fill","code":"SONA-2048","target":"field","x":true,"y":85}'
        if prompt.startswith("save "):
            saved = prompt[5:]
        if prompt == "recall":
            answer = saved or "empty"
        if prompt == "retry":
            answer = str(attempts)
        notify("item/completed", turnId=tid,
               item={"id": "x", "type": "agentMessage", "text": answer})
        notify("turn/completed", turn={"id": tid, "status": "completed"})
        notify("item/agentMessage/delta", turnId=tid, itemId="x", delta="late")
    elif m == "turn/interrupt":
        assert p == {"threadId": "t", "turnId": tid}
        emit(id=i, result={})
        if prompt == "ignore-interrupt":
            continue
        if prompt == "late-plan":
            answer = '{"action":"fill","target":"field","code":"SONA-2048","x":171,"y":85}'
            notify("item/completed", turnId=tid, item={"id": "x", "type": "agentMessage", "text": answer})
            notify("turn/completed", turn={"id": tid, "status": "completed"})
            continue
        if prompt == "race":
            notify("item/completed", turnId=tid,
                   item={"id": "x", "type": "agentMessage", "text": "finished first"})
            notify("turn/completed", turn={"id": tid, "status": "completed"})
            continue
        notify("turn/completed", turn={"id": tid, "status": "interrupted"})
    else:
        raise AssertionError(m)
