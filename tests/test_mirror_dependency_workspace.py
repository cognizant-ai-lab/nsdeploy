import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from typing import Dict
from typing import List
from typing import Optional
from unittest import mock

from nsdeploy.dependency_sources.empty_dependency_source import EmptyDependencySource
from nsdeploy.dependency_sources.local_dependency_source import LocalDependencySource
from nsdeploy.dependency_sources.mirror_dependency_workspace import MirrorDependencyWorkspace
from tests.dictionary_dependency_source import DictionaryDependencySource


# pylint: disable-next=too-many-public-methods  # one test per behaviour of an eight-method interface
class TestMirrorDependencyWorkspace(unittest.TestCase):
    """A workspace written once over any content source.

    What these tests pin is `DependencyWorkspace`'s contract: which source path a logical
    path resolves to, that a materialized file lands at the *logical* path, that a
    file the source has dropped does not survive in the mirror, and that a network's
    own include cannot write outside the directory the workspace was given.
    """

    def setUp(self) -> None:
        """
        Give each test an empty mirror and a repository-shaped dependency source.
        """
        # The mirror sits inside a directory of its own, so a test that checks nothing
        # was written beside it looks at a directory this test owns rather than at the
        # system temporary directory, which everything else shares.
        self.base: Path = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.base)
        self.mirror: Path = self.base / "mirror"
        self.mirror.mkdir()
        self.source: DictionaryDependencySource = DictionaryDependencySource({
            "registries/aaosa.hocon": b"{}",
            "coded_tools/web_fetch.py": b"VALUE = 1\n",
        })
        self.workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)

    # --- identity and directories -----------------------------------------
    def test_the_identity_is_the_content_sources(self):
        """A reader needs the source named, not the mirror it was copied into."""
        self.assertEqual(self.workspace.identity(), "fake:source")

    def test_the_include_base_is_the_mirror(self):
        """It is what pyhocon parses a network against."""
        self.assertEqual(self.workspace.include_base(), self.mirror)

    def test_the_import_root_is_the_mirror(self):
        """It is what goes on sys.path, and a coded tool sits in a package under it."""
        self.assertEqual(self.workspace.import_root(), self.mirror)

    # --- the listing -------------------------------------------------------
    def test_the_listing_is_asked_for_once_per_workspace(self):
        """Over a network source it is the expensive question."""
        self.workspace.resolve("registries/aaosa.hocon")
        self.workspace.resolve("coded_tools/web_fetch.py")
        self.assertEqual(self.source.listings, 1)

    # --- resolution --------------------------------------------------------
    def test_a_path_the_source_holds_outright_resolves_to_itself(self):
        """A path the source holds outright resolves to itself."""
        self.assertEqual(self.workspace.resolve("registries/aaosa.hocon"), "registries/aaosa.hocon")

    def test_a_nested_copy_is_found_by_the_path_a_network_asks_for(self):
        """A network names `registries/aaosa.hocon`; a source may keep it under its
        own package directory."""
        files: Dict[str, bytes] = {"neuro_san_studio/registries/aaosa.hocon": b"{}"}
        nested: DictionaryDependencySource = DictionaryDependencySource(files)
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(nested, self.mirror)
        self.assertEqual(workspace.resolve("registries/aaosa.hocon"),
                         "neuro_san_studio/registries/aaosa.hocon")

    def test_the_least_nested_copy_wins(self):
        """A source that vendors a second copy deeper in its tree must not shadow the
        canonical one."""
        many: DictionaryDependencySource = DictionaryDependencySource({
            "vendor/third_party/neuro_san_studio/registries/aaosa.hocon": b"deep",
            "neuro_san_studio/registries/aaosa.hocon": b"canonical",
        })
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(many, self.mirror)
        self.assertEqual(workspace.resolve("registries/aaosa.hocon"),
                         "neuro_san_studio/registries/aaosa.hocon")

    def test_a_file_name_resolves_when_no_directory_matches(self):
        """The last fallback: a source that arranges its registries differently still
        answers for the file a network named."""
        moved: DictionaryDependencySource = DictionaryDependencySource({"configs/aaosa.hocon": b"{}"})
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(moved, self.mirror)
        self.assertEqual(workspace.resolve("registries/aaosa.hocon"), "configs/aaosa.hocon")

    def test_a_file_the_source_does_not_hold_resolves_to_none(self):
        """A file the source does not hold resolves to None."""
        self.assertIsNone(self.workspace.resolve("registries/absent.hocon"))

    # --- reading -----------------------------------------------------------
    def test_a_file_is_read_as_text_without_touching_the_mirror(self):
        """For everything parsed rather than included, so a reader need not
        materialize to look."""
        self.assertEqual(self.workspace.read_text("registries/aaosa.hocon"), "{}")
        self.assertEqual(list(self.mirror.iterdir()), [])

    def test_reading_follows_the_same_resolution_as_materializing(self):
        """Otherwise a network could be parsed from one copy and built from another."""
        files: Dict[str, bytes] = {"neuro_san_studio/registries/aaosa.hocon": b'{"nested": true}'}
        nested: DictionaryDependencySource = DictionaryDependencySource(files)
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(nested, self.mirror)
        self.assertEqual(workspace.read_text("registries/aaosa.hocon"), '{"nested": true}')

    def test_a_file_the_source_does_not_hold_reads_as_none(self):
        """A file the source does not hold reads as None."""
        self.assertIsNone(self.workspace.read_text("registries/absent.hocon"))

    def test_a_file_that_is_not_text_is_reported_rather_than_mangled(self):
        """Replacing undecodable bytes would hand pyhocon a file that is not what the
        source holds."""
        binary: DictionaryDependencySource = DictionaryDependencySource({"registries/aaosa.hocon": b"\xff\xfe\x00"})
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(binary, self.mirror)
        with self.assertRaises(UnicodeDecodeError):
            workspace.read_text("registries/aaosa.hocon")

    # --- materializing -----------------------------------------------------
    def test_a_materialized_file_lands_under_the_mirror(self):
        """A materialized file lands under the mirror."""
        local: Optional[Path] = self.workspace.materialize("registries/aaosa.hocon")
        self.assertEqual(local, self.mirror / "registries/aaosa.hocon")
        self.assertEqual(local.read_bytes(), b"{}")

    def test_a_file_is_mirrored_at_the_logical_path_not_the_sources(self):
        """An included file names its siblings the way the network does, so pyhocon
        has to find them under the names the network uses."""
        files: Dict[str, bytes] = {"neuro_san_studio/registries/aaosa.hocon": b"{}"}
        nested: DictionaryDependencySource = DictionaryDependencySource(files)
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(nested, self.mirror)
        workspace.materialize("registries/aaosa.hocon")
        self.assertTrue((self.mirror / "registries/aaosa.hocon").is_file())
        self.assertFalse((self.mirror / "neuro_san_studio").exists())

    def test_a_file_the_source_has_dropped_does_not_survive_in_the_mirror(self):
        """A copy from an earlier build must not satisfy an include the source no
        longer holds."""
        mirrored: Path = self.mirror / "registries/aaosa.hocon"
        self.workspace.materialize("registries/aaosa.hocon")
        self.source.files.pop("registries/aaosa.hocon")
        # The next build, with a workspace of its own.
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertIsNone(later.materialize("registries/aaosa.hocon"))
        self.assertFalse(mirrored.exists())

    def test_a_missing_include_naming_a_mirror_directory_leaves_it(self):
        """A directory at a missing file's path holds other files' copies, and an
        include is not an error worth aborting a build for."""
        self.workspace.materialize("registries/aaosa.hocon")
        self.assertIsNone(self.workspace.materialize("registries"))
        self.assertTrue((self.mirror / "registries/aaosa.hocon").is_file())

    def test_an_unchanged_mirror_file_is_not_written_again(self):
        """A pre-seeded mirror on a read-only filesystem still has to serve a build."""
        self.workspace.materialize("registries/aaosa.hocon")
        with mock.patch.object(MirrorDependencyWorkspace, "_write", side_effect=AssertionError("written")):
            local: Optional[Path] = self.workspace.materialize("registries/aaosa.hocon")
        self.assertEqual(local, self.mirror / "registries/aaosa.hocon")

    def test_a_changed_mirror_file_is_written_again(self):
        """Skipping the write must not keep an old copy."""
        self.workspace.materialize("registries/aaosa.hocon")
        self.source.files["registries/aaosa.hocon"] = b"{ changed }"
        local: Optional[Path] = self.workspace.materialize("registries/aaosa.hocon")
        self.assertEqual(local.read_bytes(), b"{ changed }")

    def test_a_source_that_cannot_be_read_is_answered_from_the_mirror(self):
        """An offline build keeps working from what an earlier build mirrored, and a
        file the mirror lacks still reports the source's failure."""
        mirrored: Path = self.mirror / "registries/aaosa.hocon"
        mirrored.parent.mkdir(parents=True)
        mirrored.write_bytes(b"{ kept }")
        self.source.broken = True
        self.assertEqual(self.workspace.materialize("registries/aaosa.hocon"), mirrored)
        self.assertEqual(mirrored.read_bytes(), b"{ kept }")
        with self.assertRaises(OSError):
            self.workspace.materialize("registries/absent.hocon")

    def test_a_source_that_cannot_be_listed_is_asked_once_per_build(self):
        """Against an unreachable source each further attempt only waits out another
        timeout, so a build does not pay one per include. The next build asks again."""
        self.source.broken = True
        with self.assertRaises(OSError):
            self.workspace.materialize("registries/aaosa.hocon")
        with self.assertRaises(OSError):
            self.workspace.materialize("coded_tools/web_fetch.py")
        self.assertEqual(self.source.listings, 1)
        self.source.broken = False
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertIsNotNone(later.materialize("registries/aaosa.hocon"))

    def test_an_offline_build_answers_a_path_that_was_missing_online_the_same_way(self) -> None:
        """A missing include does not stop an online build, so the same network has to
        rebuild offline. A path no build asked for still reports the source's failure."""
        self.assertIsNone(self.workspace.materialize("registries/absent.hocon"))
        self.source.broken = True
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertIsNone(later.materialize("registries/absent.hocon"))
        with self.assertRaises(OSError):
            later.materialize("registries/never_asked.hocon")

    def test_a_missing_path_that_comes_back_loses_its_record(self) -> None:
        """Once the source holds the file again, it is not answered as missing any more."""
        records: Path = self.mirror / MirrorDependencyWorkspace.MISSING_DIR
        self.assertIsNone(self.workspace.materialize("registries/late.hocon"))
        self.assertEqual(len(list(records.iterdir())), 1)
        self.source.files["registries/late.hocon"] = b"{ late }"
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertEqual(later.materialize("registries/late.hocon"), self.mirror / "registries/late.hocon")
        self.assertEqual(list(records.iterdir()), [])

    def test_a_record_does_not_hide_a_file_the_listing_holds_again(self) -> None:
        """The listing outranks a record. A recorded path the listing holds again reports a failed read."""
        self.assertIsNone(self.workspace.materialize("registries/late.hocon"))
        self.source.files["registries/late.hocon"] = b"{ late }"
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        with mock.patch.object(self.source, "read", side_effect=TimeoutError("timed out")):
            with self.assertRaises(TimeoutError):
                later.materialize("registries/late.hocon")

    def test_an_offline_build_answers_a_missing_path_naming_a_mirror_folder(self) -> None:
        """A missing include can name a folder that holds other files' copies. Offline it is
        answered as missing too, and the folder is kept."""
        self.workspace.materialize("registries/aaosa.hocon")
        self.assertIsNone(self.workspace.materialize("registries"))
        self.source.broken = True
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertIsNone(later.materialize("registries"))
        self.assertTrue((self.mirror / "registries/aaosa.hocon").is_file())

    def test_missing_paths_inside_one_another_are_each_answered_offline(self) -> None:
        """One missing path can be a folder of another. Each is recorded whichever is asked first."""
        paths: List[str] = ["config/extra", "config/extra/dev.hocon", "other/deep/dev.hocon", "other/deep"]
        path: str
        # Online, each pair is asked shorter path first, then longer path first.
        for path in paths:
            self.assertIsNone(self.workspace.materialize(path))
        self.source.broken = True
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        # Offline, every path is answered as missing again.
        for path in paths:
            with self.subTest(path=path):
                self.assertIsNone(later.materialize(path))

    def test_a_source_that_no_longer_exists_is_an_error_even_with_a_copy(self) -> None:
        """A deleted checkout or branch stops the build instead of running it on old
        copies, on every call of the build, and the listing is still asked for once."""
        mirrored: Optional[Path] = self.workspace.materialize("registries/aaosa.hocon")
        self.source.gone = True
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        with self.assertRaises(FileNotFoundError):
            later.materialize("registries/aaosa.hocon")
        with self.assertRaises(FileNotFoundError):
            later.materialize("coded_tools/web_fetch.py")
        self.assertEqual(self.source.listings, 2)
        self.assertTrue(mirrored.is_file())

    def test_the_record_of_missing_paths_is_out_of_reach_of_a_network(self) -> None:
        """A network's own include lines cannot read or remove the record."""
        self.assertIsNone(self.workspace.materialize("registries/absent.hocon"))
        record: Path = next((self.mirror / MirrorDependencyWorkspace.MISSING_DIR).iterdir())
        self.assertIsNone(self.workspace.materialize(MirrorDependencyWorkspace.MISSING_DIR + "/" + record.name))
        self.assertIsNone(self.workspace.materialize(MirrorDependencyWorkspace.MISSING_DIR))
        self.assertTrue(record.is_file())
        self.source.broken = True
        later: MirrorDependencyWorkspace = MirrorDependencyWorkspace(self.source, self.mirror)
        self.assertIsNone(later.materialize("registries/absent.hocon"))

    def test_a_missing_path_is_answered_when_it_cannot_be_recorded(self) -> None:
        """A mirror on a read-only filesystem still answers a missing include, with a warning."""
        logged: Any
        with mock.patch("pathlib.Path.touch", side_effect=PermissionError("read-only")):
            with self.assertLogs(MirrorDependencyWorkspace.LOGGER, level="WARNING") as logged:
                self.assertIsNone(self.workspace.materialize("registries/absent.hocon"))
        self.assertIn("cannot record", logged.output[0])

    def test_a_path_leaving_the_mirror_is_refused(self):
        """A logical path comes from a network's own include lines, so it is input."""
        escaped: Path = self.base / "escaped.hocon"
        self.source.files["escaped.hocon"] = b"{}"
        self.assertIsNone(self.workspace.materialize("../escaped.hocon"))
        self.assertFalse(escaped.exists())

    # --- coded tools -------------------------------------------------------
    def test_a_coded_tool_is_written_inside_an_importable_package(self):
        """Python imports a module through its package, so the marker is part of the
        job rather than someone else's."""
        self.assertTrue(self.workspace.ensure_coded_tool("web_fetch.py"))
        self.assertTrue((self.mirror / "coded_tools/__init__.py").is_file())
        self.assertEqual((self.mirror / "coded_tools/web_fetch.py").read_bytes(), b"VALUE = 1\n")

    def test_the_package_marker_is_written_even_when_the_tool_is_absent(self):
        """An empty coded_tools package is harmless; a module without one is
        unreachable, and the next tool found would then need the marker anyway."""
        self.assertFalse(self.workspace.ensure_coded_tool("absent.py"))
        self.assertTrue((self.mirror / "coded_tools/__init__.py").is_file())

    # --- over a real content source ----------------------------------------
    def test_the_workspace_reads_a_local_checkout_through_the_same_seam(self):
        """The workspace is written once over any DependencySource, so a checkout needs
        no code of its own here."""
        checkout: Path = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, checkout)
        (checkout / "neuro_san_studio" / "registries").mkdir(parents=True)
        (checkout / "neuro_san_studio" / "registries" / "aaosa.hocon").write_text("{}", encoding="utf-8")
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(LocalDependencySource(checkout), self.mirror)
        self.assertEqual(workspace.identity(), str(checkout))
        self.assertEqual(workspace.read_text("registries/aaosa.hocon"), "{}")
        self.assertEqual(workspace.materialize("registries/aaosa.hocon"),
                         self.mirror / "registries/aaosa.hocon")

    def test_a_workspace_over_an_empty_source_answers_rather_than_fails(self):
        """A self-contained network has no dependency source, and the build takes the
        same path it takes over a checkout — it just resolves nothing."""
        workspace: MirrorDependencyWorkspace = MirrorDependencyWorkspace(EmptyDependencySource(), self.mirror)
        self.assertIsNone(workspace.resolve("registries/aaosa.hocon"))
        self.assertIsNone(workspace.read_text("registries/aaosa.hocon"))
        self.assertIsNone(workspace.materialize("registries/aaosa.hocon"))
        self.assertFalse(workspace.ensure_coded_tool("web_fetch.py"))


if __name__ == "__main__":
    unittest.main()
