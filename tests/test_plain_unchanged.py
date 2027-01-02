"""A write-up file whose words did not change keeps its old time, so the hourly run has nothing to push."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "jobs"))
import plain


def test_same_words_keep_the_file():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x-plain.json")
        assert plain._dump(dict(written="2027-01-02T04:40Z", tests={"moat": "Pass."}, n=(1, 2)), p)
        before = open(p).read()
        assert not plain._dump(dict(written="2027-01-02T05:36Z", tests={"moat": "Pass."}, n=(1, 2)), p)
        assert open(p).read() == before
        assert plain._dump(dict(written="2027-01-02T05:36Z", tests={"moat": "Fail."}, n=(1, 2)), p)
        assert json.load(open(p)) == dict(written="2027-01-02T05:36Z", tests={"moat": "Fail."}, n=[1, 2])


def test_a_broken_file_is_written_again():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "x-plain.json")
        open(p, "w").write("{not json")
        assert plain._dump(dict(written="t", a=1), p)
        assert json.load(open(p)) == dict(written="t", a=1)
