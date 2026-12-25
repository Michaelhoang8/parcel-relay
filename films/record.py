"""Send the same twelve pictures through every mix of problem and rules, for real, and write down what happens.

Each run opens real DICOM connections between two programs on this computer: one sends, one receives.

python -m films.record            record every mix again
python -m films.record --check    record them all and compare with recorded.json
"""

import copy
import hashlib
import io
import itertools
import json
import logging
import socket
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

import pydicom
from pydicom.dataset import Dataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
from pynetdicom import AE, evt
from pynetdicom.sop_class import MRImageStorage, StorageCommitmentPushModel, StorageCommitmentPushModelInstance

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
PROBLEMS = ["nothing", "reply", "cut", "stop", "flip", "twin"]
SENDER = ["give-up", "again"]
TWICE = ["both", "newest", "first", "compare"]
CHECK = ["nobody", "list"]
K = 7  # the picture that has the trouble, counting from 1
STOP = 9  # how many go out before the sending computer falls asleep
logging.getLogger("pynetdicom").setLevel(logging.CRITICAL)


def pictures():
    """The twelve originals, in the order they sit in the scanner."""
    with zipfile.ZipFile(ROOT / "sources/rider-phantom-series.zip") as archive:
        found = [pydicom.dcmread(io.BytesIO(archive.read(name))) for name in archive.namelist() if name.endswith(".dcm")]
    return sorted(found, key=lambda one: float(one.ImagePositionPatient[2]))


def pixels(one):
    return hashlib.sha256(one.PixelData).hexdigest()


def whole(one):
    out = io.BytesIO()
    pydicom.dcmwrite(out, one, enforce_file_format=True)
    return hashlib.sha256(out.getvalue()).hexdigest()


class Receiver:
    """Saves what arrives. `twice` is the rule for an ID it already has."""

    def __init__(self, folder, twice, lose_reply_to):
        self.keep, self.aside, self.twice, self.lose = folder / "keep", folder / "aside", twice, lose_reply_to
        self.keep.mkdir()
        self.aside.mkdir()
        self.log, self.stores, self.called = [], 0, None
        ae = AE(ae_title="RECEIVER")
        ae.add_supported_context(MRImageStorage, ExplicitVRLittleEndian)
        ae.add_supported_context(StorageCommitmentPushModel)
        self.server = ae.start_server(("127.0.0.1", 0), block=False, evt_handlers=[(evt.EVT_C_STORE, self.store), (evt.EVT_N_ACTION, self.asked)])
        self.port = self.server.socket.getsockname()[1]

    def store(self, event):
        one = event.dataset
        one.file_meta = event.file_meta
        self.stores += 1
        uid = one.SOPInstanceUID
        have = sorted(self.keep.glob(f"{uid}*.dcm"))
        did = "saved"
        if not have:
            one.save_as(self.keep / f"{uid}.dcm", enforce_file_format=True)
        elif self.twice == "both":
            one.save_as(self.keep / f"{uid}.{len(have) + 1}.dcm", enforce_file_format=True)
            did = "saved-too"
        elif self.twice == "newest":
            one.save_as(have[0], enforce_file_format=True)
            did = "replaced"
        elif self.twice == "first":
            did = "ignored"
        elif whole(pydicom.dcmread(have[0])) == whole(one):
            did = "same"
        else:
            one.save_as(self.aside / f"{uid}.{len(list(self.aside.iterdir())) + 1}.dcm", enforce_file_format=True)
            did = "aside"
        self.log.append(did)
        if self.stores == self.lose:
            event.assoc.abort()  # the picture is on disk, but the sender never hears
        return 0x0000

    def asked(self, event):
        """The standard's own check: here is a list of IDs, do you have them all?"""
        reply, wanted = Dataset(), event.action_information
        reply.TransactionUID = wanted.TransactionUID
        reply.ReferencedSOPSequence, reply.FailedSOPSequence = [], []
        for item in wanted.ReferencedSOPSequence:
            here = any(self.keep.glob(f"{item.ReferencedSOPInstanceUID}*.dcm"))
            back = Dataset()
            back.ReferencedSOPClassUID, back.ReferencedSOPInstanceUID = item.ReferencedSOPClassUID, item.ReferencedSOPInstanceUID
            if not here:
                back.FailureReason = 0x0112
            (reply.ReferencedSOPSequence if here else reply.FailedSOPSequence).append(back)
        if not reply.FailedSOPSequence:
            del reply.FailedSOPSequence
        self.called = reply
        return 0x0000, None

    def answer(self, port):
        ae = AE(ae_title="RECEIVER")
        ae.add_requested_context(StorageCommitmentPushModel)
        link = ae.associate("127.0.0.1", port, ae_title="SENDER", ext_neg=[pynet_role()])
        assert link.is_established
        failed = "FailedSOPSequence" in self.called
        status, _ = link.send_n_event_report(self.called, 2 if failed else 1, StorageCommitmentPushModel, StorageCommitmentPushModelInstance)
        assert status.Status == 0
        link.release()


def pynet_role():
    from pynetdicom import build_role

    return build_role(StorageCommitmentPushModel, scp_role=True)


class Cable:
    """A plain TCP pipe that can be cut once, after so many bytes."""

    def __init__(self, port, cut_after=None):
        self.to, self.left, self.done = port, cut_after, cut_after is None
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                one, _ = self.server.accept()
            except OSError:
                return
            two = socket.create_connection(("127.0.0.1", self.to))
            threading.Thread(target=self.pipe, args=(one, two, True), daemon=True).start()
            threading.Thread(target=self.pipe, args=(two, one, False), daemon=True).start()

    def pipe(self, a, b, counted):
        try:
            while data := a.recv(65536):
                if counted and not self.done:
                    if len(data) >= self.left:
                        b.sendall(data[: self.left])
                        self.done = True
                        break
                    self.left -= len(data)
                b.sendall(data)
        except OSError:
            pass
        for end in (a, b):
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def run(folder, originals, problem, sender, twice, check):
    going = copy.deepcopy(originals)
    if problem == "twin":  # the scanner gives the next picture the same ID by mistake
        going[K].SOPInstanceUID = going[K - 1].SOPInstanceUID
        going[K].file_meta.MediaStorageSOPInstanceUID = going[K - 1].SOPInstanceUID
    sizes = [len(one.PixelData) for one in going]
    receiver = Receiver(folder, twice, K if problem == "reply" else None)
    cable = Cable(receiver.port, sum(sizes[: K - 1]) + sizes[K - 1] // 2 if problem == "cut" else None)
    ae = AE(ae_title="SENDER")
    ae.add_requested_context(MRImageStorage, ExplicitVRLittleEndian)
    ae.add_requested_context(StorageCommitmentPushModel)
    steps, failed, link = [], [], None

    def send(one, name, kind="picture"):
        nonlocal link
        if link is None or not link.is_established:
            link = ae.associate("127.0.0.1", cable.port, ae_title="RECEIVER")
            assert link.is_established
        before = len(receiver.log)
        status = link.send_c_store(one)
        ok = "Status" in status and status.Status == 0
        if not ok:
            link.join(timeout=5)
            link = None
        did = receiver.log[before] if len(receiver.log) > before else "never-arrived"
        steps.append({"send": name, "kind": kind, "did": did, "heard": ok})
        return ok

    for number, one in enumerate(going, 1):
        if problem == "stop" and number > STOP:
            break
        if not send(one, number) and not (sender == "again" and send(one, number, "again")):
            failed.append(number)
    if problem == "flip":  # someone mirrors a picture and sends it with the ID it already had
        mirrored = copy.deepcopy(going[K - 1])
        mirrored.PixelData = mirrored.pixel_array[:, ::-1].tobytes()
        send(mirrored, K, "flipped")
    asked = None
    if check == "list":
        heard, ready = [], threading.Event()

        def report(event):
            heard.append(event.event_information)
            ready.set()
            return 0x0000, None

        home = AE(ae_title="SENDER")
        home.add_supported_context(StorageCommitmentPushModel, scu_role=True, scp_role=True)
        server = home.start_server(("127.0.0.1", 0), block=False, evt_handlers=[(evt.EVT_N_EVENT_REPORT, report)])
        want = Dataset()
        want.TransactionUID = generate_uid()
        want.ReferencedSOPSequence = []
        for one in going:
            item = Dataset()
            item.ReferencedSOPClassUID, item.ReferencedSOPInstanceUID = one.SOPClassUID, one.SOPInstanceUID
            want.ReferencedSOPSequence.append(item)
        if link is None or not link.is_established:
            link = ae.associate("127.0.0.1", cable.port, ae_title="RECEIVER")
        status, _ = link.send_n_action(want, 1, StorageCommitmentPushModel, StorageCommitmentPushModelInstance)
        assert status.Status == 0
        receiver.answer(server.socket.getsockname()[1])
        assert ready.wait(5)
        server.shutdown()
        gone = {item.ReferencedSOPInstanceUID for item in heard[0].get("FailedSOPSequence", [])}
        asked = [number for number, one in enumerate(going, 1) if one.SOPInstanceUID in gone]
        steps.append({"ask": True, "missing": asked})
        failed = asked[:]
        if sender == "again":
            for number in asked:
                if send(going[number - 1], number, "again"):
                    failed.remove(number)
    if link is not None and link.is_established:
        link.release()
    receiver.server.shutdown()
    cable.server.close()

    # Judge the folder by the pictures themselves, not by what either program said.
    truth = {pixels(one): number for number, one in enumerate(originals, 1)}
    mirror = {hashlib.sha256(one.pixel_array[:, ::-1].tobytes()).hexdigest(): number for number, one in enumerate(originals, 1)}

    def look(where):
        out = []
        for path in where.glob("*.dcm"):
            mark = pixels(pydicom.dcmread(path))
            out.append([truth[mark], "right"] if mark in truth else [mirror[mark], "flipped"])
        return sorted(out)

    kept, aside = look(receiver.keep), look(receiver.aside)
    good = kept == [[number, "right"] for number in range(1, 13)]
    return {"steps": steps, "kept": kept, "aside": aside, "failed": failed, "good": good, "told": bool(failed or aside)}


def everything():
    originals, out = pictures(), {}
    assert len(originals) == 12
    for mix in itertools.product(PROBLEMS, SENDER, TWICE, CHECK):
        with tempfile.TemporaryDirectory() as folder:
            out["/".join(mix)] = run(Path(folder), originals, *mix)
    return out


if __name__ == "__main__":
    got = everything()
    path = HERE / "recorded.json"
    if "--check" in sys.argv:
        sys.exit("The recording is different this time.") if got != json.loads(path.read_text()) else print("Same as recorded:", len(got), "runs")
    else:
        path.write_text(json.dumps(got, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")
        for rules in itertools.product(SENDER, TWICE, CHECK):
            row = [got["/".join((p, *rules))] for p in PROBLEMS]
            print(" ".join(rules).ljust(24), " ".join(("good" if r["good"] else "bad ") + ("!" if r["told"] else ".") for r in row))
