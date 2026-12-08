"""R13-S02 fixture-only ZIP metadata, without Oracle/stdlib global patches."""
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


def unix_zip_info(filename="NoName", date_time=(1980, 1, 1, 0, 0, 0)):
    info = ZipInfo(filename, date_time=date_time)
    # Preserve the original Linux fixture's raw member name, including an
    # intentionally invalid backslash. Native Windows ZipInfo sanitizes it.
    # Retain the original constructor's NUL truncation on both hosts.
    info.filename = filename.split("\x00", 1)[0]
    info.create_system = 3
    return info


def append_member(package, name, data=b"x", *, compression=ZIP_STORED, external_attr=None):
    stream = BytesIO(package)
    with ZipFile(stream, mode="a") as archive:
        member = unix_zip_info(name)
        member.compress_type = compression
        if external_attr is not None:
            member.external_attr = external_attr
        archive.writestr(member, data)
    return stream.getvalue()


def approved_collector_source(original, kind):
    """Review guard for static copies, never an executable-source loader.

    Collectors are separate committed scripts. This only proves that their
    vector/Oracle code has no changes beyond the approved fixture construction.
    """
    header = "# R13-S02 static collector: explicit synthetic ZIP creator OS, original generator retained.\n"
    if kind == "trust":
        old = "from zipfile import ZipFile,ZipInfo\n"
        new = "from zipfile import ZipFile\nsys.path.insert(0,str(Path(__file__).resolve().parents[4]/'tools'))\nfrom synthetic_zip import unix_zip_info as ZipInfo\n"
        if original.count(old) != 1:
            raise ValueError("unexpected original Trust fixture import")
        source = original.replace(old, new)
    elif kind == "package":
        old = "from zipfile import ZipFile,ZipInfo,ZIP_STORED,ZIP_DEFLATED\n"
        new = "from zipfile import ZipFile,ZIP_STORED,ZIP_DEFLATED\nsys.path.insert(0,str(Path(__file__).resolve().parents[4]/'tools'))\nimport synthetic_zip as _fixture_zip\n"
        if original.count(old) != 1 or original.count("h['_append_member']") != 5 or original.count("ZipInfo(") != 4 or original.count("z.open(name,'w',force_zip64=True)") != 1:
            raise ValueError("unexpected original Package fixture construction")
        # A wildcard Oracle import also exports stdlib ZipInfo. Qualify every
        # fixture constructor through our private module binding so it cannot
        # silently fall back to native host defaults.
        source = original.replace(old, new).replace("h['_append_member']", "_fixture_zip.append_member").replace("ZipInfo(", "_fixture_zip.unix_zip_info(").replace("z.open(name,'w',force_zip64=True)", "z.open(_fixture_zip.unix_zip_info(name),'w',force_zip64=True)")
    else:
        raise ValueError("unknown synthetic ZIP collector")
    return header + source


def verify_collector(original, collector, kind):
    if Path(collector).read_text(encoding="utf-8") != approved_collector_source(Path(original).read_text(encoding="utf-8"), kind):
        raise ValueError("unapproved synthetic ZIP collector source change")
