"""Build the Reader's optional ODbL street/building extract from local files only."""
import argparse
import json
import tempfile
import zipfile
from pathlib import Path

import shapefile
from pyproj import Transformer
from shapely import wkt
from shapely.geometry import shape
from shapely.ops import transform, unary_union


def build(edition, archive, timestamp):
    boundary = edition["local_map"]["municipality_area"]["geometry"]
    if boundary["crs"] != 2039:
        raise ValueError("Expected ITM municipality")
    area = unary_union([wkt.loads(value) for value in boundary["wkts"]])
    coverage = area.buffer(200)
    bounds = Transformer.from_crs(2039, 4326, always_xy=True).transform_bounds(*coverage.bounds)
    project = Transformer.from_crs(4326, 2039, always_xy=True).transform
    data = dict(city=edition["city"], crs=2039, date=timestamp, source="© OpenStreetMap contributors · Geofabrik · ODbL 1.0",
                roads=[], buildings=[], streets={})
    longest = {}
    with zipfile.ZipFile(archive) as source, tempfile.TemporaryDirectory() as folder:
        for name, key in [("roads", "roads"), ("buildings_a", "buildings")]:
            base = "gis_osm_" + name + "_free_1"
            for ext in (".shp", ".shx", ".dbf"):
                source.extract(base + ext, folder)
            with shapefile.Reader(str(Path(folder) / (base + ".shp"))) as reader:
                for obj in reader.iterShapes(bbox=bounds):
                    geometry = transform(project, shape(obj))
                    if not geometry.is_valid:
                        geometry = geometry.buffer(0)
                    if not coverage.intersects(geometry):
                        continue
                    clipped = geometry.intersection(coverage)
                    text = wkt.dumps(clipped, rounding_precision=1, trim=True)
                    if key == "buildings":
                        data[key].append(text)
                        continue
                    row = reader.record(obj.oid).as_dict()
                    label = row["name"] or ""
                    data[key].append([label, row["fclass"], text])
                    if label:
                        inside = geometry.intersection(area)
                        for part in getattr(inside, "geoms", [inside]):
                            if part.length > longest.get(label, 0) and part.geom_type == "LineString":
                                point = part.interpolate(.5, normalized=True)
                                data["streets"][label] = [round(point.x, 2), round(point.y, 2)]
                                longest[label] = part.length
    if not data["streets"] or not data["buildings"]:
        raise ValueError("No usable municipal coverage")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("edition", "archive", "timestamp", "output"):
        parser.add_argument(arg)
    args = parser.parse_args()
    result = build(json.loads(Path(args.edition).read_bytes()), args.archive, args.timestamp)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf8")
    print({k: len(result[k]) for k in ("roads", "buildings", "streets")})
