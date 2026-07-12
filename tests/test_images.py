"""T7 image-fetch tests — network fully mocked, nothing touches the CDN."""

import responses

from ygo_graph import images, store


def _seed(db_path, cards):
    conn = store.connect(db_path)
    with conn:
        store.upsert_cards(conn, cards)
    conn.close()


# One card with TWO artworks (alt art) so we cover the art-id keying.
CARD = {
    "id": 100, "name": "Twin Art Dragon", "desc": "x",
    "card_images": [
        {"id": 100, "image_url": "https://cdn/full/100.jpg",
         "image_url_small": "https://cdn/small/100.jpg",
         "image_url_cropped": "https://cdn/crop/100.jpg"},
        {"id": 101, "image_url": "https://cdn/full/101.jpg",
         "image_url_small": "https://cdn/small/101.jpg",
         "image_url_cropped": "https://cdn/crop/101.jpg"},
    ],
}


def test_targets_cover_all_arts_and_variants(db_path, tmp_path):
    _seed(db_path, [CARD])
    conn = store.connect(db_path)
    targets = images._targets(conn, ["full", "small"], tmp_path)
    conn.close()
    # 2 arts x 2 variants = 4 targets.
    paths = sorted(str(t.path.relative_to(tmp_path)) for t in targets)
    assert paths == ["full/100.jpg", "full/101.jpg", "small/100.jpg", "small/101.jpg"]


def test_missing_variant_url_is_skipped(db_path, tmp_path):
    card = {"id": 200, "name": "No Crop", "desc": "x",
            "card_images": [{"id": 200, "image_url": "https://cdn/full/200.jpg"}]}
    _seed(db_path, [card])
    conn = store.connect(db_path)
    targets = images._targets(conn, ["full", "cropped"], tmp_path)
    conn.close()
    # Only the full URL exists; cropped has no url -> no target.
    assert [str(t.path.relative_to(tmp_path)) for t in targets] == ["full/200.jpg"]


@responses.activate
def test_download_writes_files(db_path, tmp_path):
    for art in (100, 101):
        responses.add(responses.GET, f"https://cdn/small/{art}.jpg",
                      body=b"\xff\xd8jpegbytes", status=200)
    _seed(db_path, [CARD])
    result = images.fetch_images(db_path, dest_dir=str(tmp_path),
                                 variants=["small"], delay=0)
    assert (result.downloaded, result.skipped, result.failed) == (2, 0, 0)
    assert (tmp_path / "small" / "100.jpg").read_bytes() == b"\xff\xd8jpegbytes"


@responses.activate
def test_existing_files_are_skipped(db_path, tmp_path):
    (tmp_path / "small").mkdir(parents=True)
    (tmp_path / "small" / "100.jpg").write_bytes(b"already")
    responses.add(responses.GET, "https://cdn/small/101.jpg", body=b"new", status=200)
    _seed(db_path, [CARD])
    result = images.fetch_images(db_path, dest_dir=str(tmp_path),
                                 variants=["small"], delay=0)
    # 100 already present -> skipped; only 101 fetched.
    assert (result.downloaded, result.skipped) == (1, 1)
    assert (tmp_path / "small" / "100.jpg").read_bytes() == b"already"


@responses.activate
def test_failed_download_is_counted_not_fatal(db_path, tmp_path):
    responses.add(responses.GET, "https://cdn/small/100.jpg", body=b"ok", status=200)
    responses.add(responses.GET, "https://cdn/small/101.jpg", status=404)
    _seed(db_path, [CARD])
    result = images.fetch_images(db_path, dest_dir=str(tmp_path),
                                 variants=["small"], delay=0, retries=0)
    assert (result.downloaded, result.failed) == (1, 1)
    assert not (tmp_path / "small" / "101.jpg").exists()


def test_unknown_variant_rejected(db_path):
    import pytest
    with pytest.raises(ValueError, match="unknown variant"):
        images.fetch_images(db_path, variants=["ginormous"])


@responses.activate
def test_summary_string(db_path, tmp_path):
    responses.add(responses.GET, "https://cdn/small/100.jpg", body=b"ok", status=200)
    responses.add(responses.GET, "https://cdn/small/101.jpg", body=b"ok", status=200)
    _seed(db_path, [CARD])
    text = images.fetch_images(db_path, dest_dir=str(tmp_path),
                               variants=["small"], delay=0).summary()
    assert "2 downloaded" in text
