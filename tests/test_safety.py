"""No LAN requests, secrets, releases or device required."""
import hashlib
import hmac
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from PIL import Image

from tools import device, images, transfer, workflow as w
from tools.local import PREFIX, PROBE, SLOT, STOCK, ROOT, digest, encoded, key_for, read, store
from tools.design import render


def app(kind, key, version="0.1", size=8192):
    data = bytearray(size)
    data[0:4] = bytes([233, 1, 2, 47])
    data[12], data[23], data[212] = 12, 1, 16
    struct.pack_into("<II", data, 24, 0x3C080020, size-32)
    data[32:36] = bytes.fromhex("3254cdab")
    data[48:48+len(version)] = version.encode()
    name = images.PROJECT.get(kind, b"stock")
    data[80:80+len(name)] = name
    data[300:332] = key
    features = b"/version /firmware /return RETURN ARMED " + (PROBE if kind == "probe" else PREFIX + version).encode()
    data[400:400+len(features)] = features
    checksum = 239
    for x in data[32:]:
        checksum ^= x
    data += bytes(15) + bytes([checksum])
    return bytes(data) + hashlib.sha256(data).digest()


class Peer:
    ip = "test-peer"
    unit = "fake-unit"
    lost = False
    writes = 0
    seq = 0
    change_second = False
    boot = 1
    previous = "stock"
    slot = 0
    valid = True

    def __init__(self, key):
        self.key = key
        self.version = STOCK
        self.raw = app("stock", key).ljust(SLOT, b"\xff")

    def sample(self):
        if self.version == PROBE:
            self.version = STOCK
            return {"version": PROBE, "mode": "RETURN ARMED"}, self.unit
        if self.version == STOCK:
            return {"version": STOCK}, self.unit
        return dict(version=self.version, mode="AUTONOMOUS", boot=f"{self.boot:032x}", slot=str(self.slot),
                    seq=self.seq, frames=22, utc=int(time.time()), recovery_ok=str(int(self.valid)),
                    previous=self.previous), self.unit

    stable = sample

    def factory(self, name, data):
        self.writes += 1
        self.version = PROBE if "probe" in name else PREFIX + "0.1"
        if self.lost:
            raise TimeoutError

    def request(self, path, body, **options):
        if path == "/return":
            assert hmac.compare_digest(body[35:], hmac.digest(self.key, body[:35], "sha256"))
            self.writes += 1
            self.version = STOCK
            return b"RETURN REQUESTED"
        assert path == "/firmware"
        raw = body if isinstance(body, bytes) else b"".join(body)
        head = raw[:140]
        assert hmac.compare_digest(head[108:], hmac.digest(self.key, head[:108], "sha256"))
        nonce, seq, cmd, _, size, sha, old = struct.unpack(">16sI4s16sI32s32s", head[:108])
        assert seq == self.seq+1 and nonce == self.boot.to_bytes(16, "big")
        self.seq = seq
        cipher = AESGCM(hmac.digest(self.key, b"OTA6" + head, "sha256"))
        if cmd == b"SAVE":
            slot = self.raw
            if self.change_second and seq % 2 == 0:
                slot = slot[:-1]+b"x"
            return b"".join(cipher.encrypt(i.to_bytes(12, "big"), slot[i:i+2048], None)
                            for i in range(0, SLOT, 2048))
        self.writes += 1
        assert cmd == b"LOAD" and len(raw) == options["size"] and old == hashlib.sha256(self.raw).digest()
        decoded = b"".join(cipher.decrypt((i*2048).to_bytes(12, "big"), raw[pos:pos+2064], None)
                           for i, pos in enumerate(range(140, len(raw), 2064)))
        assert size == len(decoded) and sha == hashlib.sha256(decoded).digest()
        self.previous = self.version[len(PREFIX):]
        self.version = PREFIX + images.field(decoded, 48).decode()
        self.slot, self.boot, self.seq = 1-self.slot, self.boot+1, 0
        if self.lost:
            raise TimeoutError
        return b"REBOOT"


class Safety(unittest.TestCase):
    def setUp(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.folder = Path(storage.name)
        self.key = key_for(self.folder, True)
        self.peer = Peer(self.key)
        printing = patch("builtins.print")
        printing.start()
        self.addCleanup(printing.stop)
        sleep = patch("time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        self.release("probe")
        self.release("starter")

    def release(self, kind, version="0.1"):
        data = app(kind, self.key, version)
        meta = dict(kind=kind, version=version, sha256=digest(data), bytes=len(data), name=kind+".bin")
        if kind == "starter":
            store(self.folder/"preview.png", b"sample")
            meta["preview"] = digest(b"sample")
        store(self.folder/meta["name"], data)
        store(self.folder/(kind+".json"), encoded(dict(meta, signature=images.seal(self.key, meta))))
        return data

    def install(self, kind="probe", **kwargs):
        plan = w.prepare(self.peer, self.folder, kind, **kwargs)
        w.apply(self.peer, self.folder, w.ticket(plan), risk=True, design_ok=True)

    def first(self):
        self.install()
        w.confirm(self.peer, self.folder, probe_lcd=True, stock_lcd=True)
        self.install("starter")
        self.peer.boot += 1
        w.confirm(self.peer, self.folder, clock_lcd=True)

    def test_image_header_checksum_size_and_trailing(self):
        good = self.release("starter")
        for byte in (0, 2, 3, 12, 23, 28, 32, 48, 80, 212, 511, -33, -1):
            bad = bytearray(good)
            bad[byte] ^= 1
            with self.subTest(byte=byte), self.assertRaises(ValueError):
                images.verify(bad, "starter", "0.1", self.key)
        for bad in (b"", good[:-5], good+b"x", bytes(SLOT+1)):
            with self.assertRaises(ValueError):
                images.verify(bad, "starter", "0.1", self.key)

    def test_wrong_key_and_app(self):
        for kind, key in (("probe", self.key), ("starter", bytes(32)), ("starter", bytes(range(32)))):
            with self.assertRaises(ValueError):
                images.verify(app("starter", self.key), kind, "0.1", key)

    def test_unapproved_and_missing_risk(self):
        plan = w.prepare(self.peer, self.folder, "probe")
        for t, risk in (("", True), ("no", True), (w.ticket(plan), False)):
            with self.assertRaises(ValueError):
                w.apply(self.peer, self.folder, t, risk=risk)
        self.assertEqual(self.peer.writes, 0)

    def test_no_probe_no_install(self):
        with self.assertRaises(ValueError):
            w.prepare(self.peer, self.folder, "starter")
        self.install()
        with self.assertRaises(ValueError):
            w.confirm(self.peer, self.folder, stock_lcd=True)
        with self.assertRaises(ValueError):
            w.prepare(self.peer, self.folder, "starter")
        w.confirm(self.peer, self.folder, probe_lcd=True, stock_lcd=True)
        plan = w.prepare(self.peer, self.folder, "starter")
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan), risk=True)

    def test_silent_probe_cannot_pass(self):
        w.save(self.folder, dict(unit=self.peer.unit, trial="sent", pending={"unit": self.peer.unit, "kind":"probe"}))
        with patch("time.monotonic", side_effect=[0,1,11]), self.assertRaises(ValueError):
            w.observe(self.peer, self.folder, seconds=10)
        with self.assertRaises(ValueError):
            w.confirm(self.peer, self.folder, probe_lcd=True, stock_lcd=True)

    def test_peer_change_and_image_change(self):
        plan = w.prepare(self.peer, self.folder, "probe")
        self.peer.unit = "different"
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan), risk=True)
        self.peer.unit = plan["unit"]
        store(self.folder/"probe.bin", b"corrupt")
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan), risk=True)
        self.assertEqual(self.peer.writes, 0)

    def test_expiry_and_plan_change(self):
        plan = w.prepare(self.peer, self.folder, "probe")
        with patch("time.time", return_value=plan["created"]+601), self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan), risk=True)
        path = self.folder/"plan.json"
        obj = read(path)
        obj["data"]["target"] = "other"
        store(path, encoded(obj))
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan), risk=True)

    def test_ack_loss_one_write_and_cold_boot(self):
        self.peer.lost = True
        self.first()
        self.release("starter", "0.2")
        with self.assertRaises(ValueError):
            w.prepare(self.peer, self.folder, "starter")
        self.install("starter", overwrite=True)
        self.assertEqual(self.peer.writes, 3)
        with self.assertRaises(ValueError):
            w.confirm(self.peer, self.folder, clock_lcd=True)
        with self.assertRaises(FileNotFoundError):
            w.apply(self.peer, self.folder, "reuse", design_ok=True)
        self.assertEqual(self.peer.writes, 3)

    def test_backup_mismatch(self):
        self.first()
        self.peer.change_second = True
        with self.assertRaisesRegex(ValueError, "두 번"):
            w.prepare(self.peer, self.folder, "restore")
        self.assertEqual(self.peer.writes, 2)

    def test_reboot_after_prepare(self):
        self.first()
        plan = w.prepare(self.peer, self.folder, "restore")
        self.peer.boot += 1
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan))
        self.assertEqual(self.peer.writes, 2)

    def test_restore_and_damaged_slot(self):
        self.first()
        self.peer.valid = False
        with self.assertRaises(ValueError):
            w.prepare(self.peer, self.folder, "restore")
        self.peer.valid = True
        self.install("restore")
        self.assertEqual(self.peer.version, STOCK)

    def test_backup_changed_on_disk(self):
        self.first()
        plan = w.prepare(self.peer, self.folder, "restore")
        store(next((self.folder/"recovery").glob("stock-*.slot")), b"broken")
        with self.assertRaises(ValueError):
            w.apply(self.peer, self.folder, w.ticket(plan))
        self.assertEqual(self.peer.writes, 2)

    def test_no_write_after_lost_connection(self):
        plan = w.prepare(self.peer, self.folder, "probe")
        with patch.object(self.peer, "factory", side_effect=ConnectionResetError) as send:
            with patch("time.monotonic", side_effect=[0,241]), self.assertRaises(ValueError):
                w.apply(self.peer, self.folder, w.ticket(plan), risk=True)
            with self.assertRaises(ValueError):
                w.prepare(self.peer, self.folder, "probe")
            self.assertEqual(send.call_count, 1)

    def test_interrupted_transfer_recognition(self):
        original = b"x"*SLOT
        image = b"y"*610704
        for stop in (413696, 444416):
            end = (stop+4095) & ~4095
            raw = image[:stop] + b"\xff"*(end-stop) + original[end:]
            self.assertEqual(transfer.interrupted_at(raw, image, original), stop)
            self.assertIsNone(transfer.interrupted_at(raw[:-1]+b"z", image, original))

    def test_local_status_parser(self):
        for raw in (b"SDP V1.2.0", b"SDC2 V1.3", b"SDC2 Probe V0.1\nIMAGE ERROR", b""):
            with self.assertRaises(ValueError):
                device.parse_status(raw)
        for ip in ("example.com", "127.0.0.1", "8.8.8.8", "::1"):
            with self.assertRaises(ValueError):
                device.Device(ip)
        self.assertEqual(device.parse_status(STOCK.encode())["version"], STOCK)
        status = device.parse_status((PREFIX+"0.1\nAUTONOMOUS\nboot="+"0"*32+
                                     " seq=0 frames=30 utc=123 slot=1 previous=stock recovery_ok=1").encode())
        self.assertEqual(status["frames"],30)

    def test_diagnostics_no_writes(self):
        with patch.object(self.peer, "request", return_value=b"let s='") as req:
            device.diagnose(self.peer, self.folder)
            req.assert_called_once_with("/javascript.js", limit=128*1024)
            page = (self.folder/"status.html").read_text("utf8")
            self.assertNotIn("<script",page)
            self.assertNotIn("let s=",page)

    def test_preview(self):
        path = render(self.folder)
        with Image.open(path) as picture:
            self.assertEqual(picture.size, (240,240))
        design = read(ROOT/"examples/clock.json")
        for override in (dict(message="한글"*15), dict(message_y=100), dict(clock_size=99)):
            path = self.folder/"test.json"
            store(path, encoded(dict(design, **override)))
            with self.assertRaises(ValueError):
                render(self.folder, path)

    def test_cannot_rebuild_during_unresolved_transfer(self):
        from tools.build import build
        w.save(self.folder, dict(unit=self.peer.unit, pending={"kind": "starter"}))
        with patch("subprocess.run") as run, self.assertRaises(ValueError):
            build(self.folder, "starter")
        run.assert_not_called()

    def test_same_app_partial_only(self):
        self.first()
        self.peer.version = PREFIX+"0.2"
        self.peer.previous = "0.1"
        original = app("starter", self.key, "0.1").ljust(SLOT,b"\xff")
        self.peer.raw = original
        state = w.record(self.folder,"state.json")
        state["active"] = self.peer.version
        w.save(self.folder, state)
        data = self.release("starter","0.3")
        plan = w.prepare(self.peer,self.folder,"starter")
        state["pending"] = plan
        w.save(self.folder,state)
        self.peer.raw = data[:2048]+bytes([255])*2048+original[4096:]
        self.peer.valid = False
        self.peer.previous = "invalid"
        with patch("time.time", return_value=plan["created"]+610):
            w.reconcile(self.peer,self.folder,w.ticket(plan))
        again = w.prepare(self.peer,self.folder,"starter")
        self.assertEqual(again["offset"],2048)
        self.assertTrue((self.folder/"recovery"/("partial-"+digest(self.peer.raw)+".slot")).is_file())
        self.release("starter","0.4")
        with self.assertRaises(ValueError):
            w.prepare(self.peer,self.folder,"starter")

    def test_retry_requires_original_and_approval(self):
        self.first()
        self.release("starter","0.2")
        plan = w.prepare(self.peer,self.folder,"starter",overwrite=True)
        with patch.object(transfer, "send_app", side_effect=TimeoutError), patch.object(w, "observe"):
            w.apply(self.peer,self.folder,w.ticket(plan),design_ok=True)
        with self.assertRaises(ValueError):
            w.reconcile(self.peer,self.folder,w.ticket(plan))
        self.peer.valid = False
        with patch("time.time",return_value=plan["created"]+620), self.assertRaises(ValueError):
            w.reconcile(self.peer,self.folder,w.ticket(plan))
        with self.assertRaises(ValueError):
            w.prepare(self.peer,self.folder,"starter")
        self.assertEqual(self.peer.writes, 2)

    def test_factory_form_and_no_other_paths(self):
        peer = object.__new__(device.Device)
        peer.ip = "test-peer"
        with self.assertRaises(ValueError):
            peer.request("/config")
        with self.assertRaises(ValueError):
            peer.request("/version",b"no")
        with patch.object(peer, "request") as send:
            peer.factory("SDC2_probe_V0.1.bin",b"sample")
            self.assertEqual(send.call_count,1)
            self.assertEqual(send.call_args.args[0],"/update_ota")
            self.assertIn(b'name="update"; filename="SDC2_probe_V0.1.bin"', send.call_args.args[1])
            self.assertIn(b"\r\n\r\nsample\r\n", send.call_args.args[1])

    def test_unstable_version_stops(self):
        peer = object.__new__(device.Device)
        with patch.object(peer, "sample", side_effect=[self.peer.sample(),self.peer.sample(),
                                                       ({"version":"unknown"},self.peer.unit)]), self.assertRaises(ValueError):
            peer.stable()

    def test_tampered_encrypted_read(self):
        from cryptography.exceptions import InvalidTag
        self.first()
        original = self.peer.request
        def altered(*args, **kwargs):
            encrypted = original(*args, **kwargs)
            return encrypted[:-1]+bytes([encrypted[-1] ^ 1])
        with patch.object(self.peer, "request", side_effect=altered), self.assertRaises(InvalidTag):
            w.prepare(self.peer,self.folder,"restore")
        self.assertEqual(self.peer.writes,2)

    def test_new_preparation_invalidates_previous_ticket(self):
        plan = w.prepare(self.peer,self.folder,"probe")
        with self.assertRaises(ValueError):
            w.prepare(self.peer,self.folder,"starter")
        with self.assertRaises(FileNotFoundError):
            w.apply(self.peer,self.folder,w.ticket(plan),risk=True)
        self.assertEqual(self.peer.writes,0)

    def test_ready_then_new_peer_at_same_ip(self):
        self.install()
        w.confirm(self.peer,self.folder,probe_lcd=True,stock_lcd=True)
        self.peer.unit = "new-unit"
        with self.assertRaises(ValueError):
            w.prepare(self.peer,self.folder,"starter")
        self.assertEqual(self.peer.writes,1)
