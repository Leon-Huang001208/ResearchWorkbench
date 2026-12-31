"""Installed distribution inventory and stdlib-equivalent metadata projection."""

import csv
import importlib.machinery
import importlib.metadata
import inspect
import sys

from ..models import CapabilityError
from ._facade import _facade


def _function_fingerprint(function):
    defaults = function.__defaults__
    keyword_defaults = function.__kwdefaults__
    closure = function.__closure__
    return (
        function,
        function.__code__,
        defaults,
        None if defaults is None else tuple(id(value) for value in defaults),
        keyword_defaults,
        (
            None
            if keyword_defaults is None
            else tuple(sorted((key, id(value)) for key, value in keyword_defaults.items()))
        ),
        closure,
        None if closure is None else tuple(id(cell.cell_contents) for cell in closure),
    )


def _function_matches(function, fingerprint):
    try:
        current = _function_fingerprint(function)
        return (
            current[0] is fingerprint[0]
            and current[1] is fingerprint[1]
            and current[2] is fingerprint[2]
            and current[3] == fingerprint[3]
            and current[4] is fingerprint[4]
            and current[5] == fingerprint[5]
            and current[6] is fingerprint[6]
            and current[7] == fingerprint[7]
        )
    except Exception:  # noqa: BLE001 - unknown callable state is never trusted
        return False


_MISSING = object()


def _descriptor_function(descriptor):
    if isinstance(descriptor, (classmethod, staticmethod)):
        return descriptor.__func__
    return descriptor if inspect.isfunction(descriptor) else _MISSING


def _optional_function_fingerprint(function):
    return None if function is _MISSING else _function_fingerprint(function)


_PACKAGES_DISTRIBUTIONS_API = importlib.metadata.packages_distributions
_DISTRIBUTIONS_API = importlib.metadata.distributions
_DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR = inspect.getattr_static(
    importlib.machinery.PathFinder, "find_distributions", _MISSING
)
_DEFAULT_DISTRIBUTION_RESOLVER = _descriptor_function(_DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR)
_DISTRIBUTION_CLASS = importlib.metadata.Distribution
_DISTRIBUTION_DISCOVER = inspect.getattr_static(importlib.metadata.Distribution, "discover")
_DISTRIBUTION_DISCOVER_RESOLVERS = inspect.getattr_static(
    importlib.metadata.Distribution, "_discover_resolvers"
)
_DISTRIBUTION_FINDER_CLASS = importlib.metadata.DistributionFinder
_DISTRIBUTION_CONTEXT_CLASS = importlib.metadata.DistributionFinder.Context
_METADATA_PATH_FINDER_CLASS = importlib.metadata.MetadataPathFinder
_METADATA_PATH_FINDER_FIND_DISTRIBUTIONS = inspect.getattr_static(
    importlib.metadata.MetadataPathFinder, "find_distributions"
)
_PATH_DISTRIBUTION_CLASS = importlib.metadata.PathDistribution
_DISTRIBUTION_FILES = inspect.getattr_static(importlib.metadata.Distribution, "files", _MISSING)
_READ_FILES_DISTINFO_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.Distribution, "_read_files_distinfo", _MISSING
)
_READ_FILES_EGGINFO_INSTALLED_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.Distribution, "_read_files_egginfo_installed", _MISSING
)
_READ_FILES_EGGINFO_SOURCES_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.Distribution, "_read_files_egginfo_sources", _MISSING
)
_READ_FILES_DISTINFO = _descriptor_function(_READ_FILES_DISTINFO_DESCRIPTOR)
_READ_FILES_EGGINFO_INSTALLED = _descriptor_function(_READ_FILES_EGGINFO_INSTALLED_DESCRIPTOR)
_READ_FILES_EGGINFO_SOURCES = _descriptor_function(_READ_FILES_EGGINFO_SOURCES_DESCRIPTOR)
_PATH_DISTRIBUTION_READ_TEXT_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.PathDistribution, "read_text", _MISSING
)
_PATH_DISTRIBUTION_LOCATE_FILE_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.PathDistribution, "locate_file", _MISSING
)
_PATH_DISTRIBUTION_READ_TEXT = _descriptor_function(_PATH_DISTRIBUTION_READ_TEXT_DESCRIPTOR)
_PATH_DISTRIBUTION_LOCATE_FILE = _descriptor_function(_PATH_DISTRIBUTION_LOCATE_FILE_DESCRIPTOR)
_PACKAGE_PATH = importlib.metadata.PackagePath
_PACKAGE_PATH_LOCATE_DESCRIPTOR = inspect.getattr_static(
    importlib.metadata.PackagePath, "locate", _MISSING
)
_PACKAGE_PATH_LOCATE = _descriptor_function(_PACKAGE_PATH_LOCATE_DESCRIPTOR)
_FILE_HASH = getattr(importlib.metadata, "FileHash", _MISSING)
_TOP_LEVEL_DECLARED = getattr(importlib.metadata, "_top_level_declared", _MISSING)
_TOP_LEVEL_INFERRED = getattr(importlib.metadata, "_top_level_inferred", _MISSING)
_DEFAULTDICT = getattr(importlib.metadata.collections, "defaultdict", _MISSING)
_ITERTOOLS_CHAIN = getattr(importlib.metadata.itertools, "chain", _MISSING)
_STARMAP = getattr(importlib.metadata, "starmap", _MISSING)
_CSV_READER = getattr(importlib.metadata.csv, "reader", _MISSING)
_ALWAYS_ITERABLE = getattr(importlib.metadata, "always_iterable", _MISSING)
_PASS_NONE = getattr(importlib.metadata, "pass_none", _MISSING)
_GETMODULENAME = getattr(importlib.metadata.inspect, "getmodulename", _MISSING)
_PACKAGES_DISTRIBUTIONS_FINGERPRINT = _function_fingerprint(_PACKAGES_DISTRIBUTIONS_API)
_DISTRIBUTIONS_FINGERPRINT = _function_fingerprint(_DISTRIBUTIONS_API)
_DEFAULT_DISTRIBUTION_RESOLVER_FINGERPRINT = _function_fingerprint(_DEFAULT_DISTRIBUTION_RESOLVER)
_DISTRIBUTION_DISCOVER_FINGERPRINT = _function_fingerprint(_DISTRIBUTION_DISCOVER.__func__)
_DISTRIBUTION_DISCOVER_RESOLVERS_FINGERPRINT = _function_fingerprint(
    _DISTRIBUTION_DISCOVER_RESOLVERS.__func__
)
_METADATA_PATH_FINDER_FIND_DISTRIBUTIONS_FINGERPRINT = _function_fingerprint(
    _METADATA_PATH_FINDER_FIND_DISTRIBUTIONS.__func__
)
_DISTRIBUTION_FILES_FINGERPRINT = _function_fingerprint(_DISTRIBUTION_FILES.fget)
_READ_FILES_DISTINFO_FINGERPRINT = _optional_function_fingerprint(_READ_FILES_DISTINFO)
_READ_FILES_EGGINFO_INSTALLED_FINGERPRINT = _optional_function_fingerprint(
    _READ_FILES_EGGINFO_INSTALLED
)
_READ_FILES_EGGINFO_SOURCES_FINGERPRINT = _optional_function_fingerprint(
    _READ_FILES_EGGINFO_SOURCES
)
_PATH_DISTRIBUTION_READ_TEXT_FINGERPRINT = _function_fingerprint(_PATH_DISTRIBUTION_READ_TEXT)
_PATH_DISTRIBUTION_LOCATE_FILE_FINGERPRINT = _function_fingerprint(_PATH_DISTRIBUTION_LOCATE_FILE)
_PACKAGE_PATH_LOCATE_FINGERPRINT = _function_fingerprint(_PACKAGE_PATH_LOCATE)
_TOP_LEVEL_DECLARED_FINGERPRINT = _optional_function_fingerprint(_TOP_LEVEL_DECLARED)
_TOP_LEVEL_INFERRED_FINGERPRINT = _optional_function_fingerprint(_TOP_LEVEL_INFERRED)
_ALWAYS_ITERABLE_FINGERPRINT = _optional_function_fingerprint(_ALWAYS_ITERABLE)
_PASS_NONE_FINGERPRINT = _optional_function_fingerprint(_PASS_NONE)
_GETMODULENAME_FINGERPRINT = _optional_function_fingerprint(_GETMODULENAME)


class InventoryMixin:
    """Installed distribution inventory and safe stdlib-equivalent metadata projection."""

    def _installed_module_distributions(self, modules=None):
        if not self._initializing:
            requested = frozenset(modules or ())
            if not requested:
                return importlib.metadata.packages_distributions()
            # Fall back before enumeration when any finder/API primitive is custom.
            # This avoids consuming a stateful finder and then invoking it a second time.
            if not self._stock_distribution_projection_supported():
                inventory = importlib.metadata.packages_distributions()
                return {module: inventory[module] for module in requested if module in inventory}
            projected = self._project_installed_module_distributions(requested, require_stock=True)
            if not self._stock_distribution_projection_supported():
                raise CapabilityError(
                    "依赖元数据发现器在检查期间发生变化",
                    "dependency_inventory_changed",
                    503,
                )
            return projected
        if self._initial_module_distributions is None:
            self._initial_module_distributions = importlib.metadata.packages_distributions()
        return self._initial_module_distributions

    @staticmethod
    def _stock_distribution_projection_supported():
        required_primitives = (
            _READ_FILES_DISTINFO,
            _READ_FILES_EGGINFO_INSTALLED,
            _READ_FILES_EGGINFO_SOURCES,
            _FILE_HASH,
            _TOP_LEVEL_DECLARED,
            _TOP_LEVEL_INFERRED,
            _DEFAULTDICT,
            _ITERTOOLS_CHAIN,
            _STARMAP,
            _CSV_READER,
            _ALWAYS_ITERABLE,
            _PASS_NONE,
            _GETMODULENAME,
        )
        if any(primitive is _MISSING for primitive in required_primitives):
            return False
        try:
            path_finder_descriptor = inspect.getattr_static(
                importlib.machinery.PathFinder, "find_distributions", _MISSING
            )
            distribution_files = inspect.getattr_static(
                importlib.metadata.Distribution, "files", _MISSING
            )
            read_files_distinfo_descriptor = inspect.getattr_static(
                importlib.metadata.Distribution, "_read_files_distinfo", _MISSING
            )
            read_files_egginfo_installed_descriptor = inspect.getattr_static(
                importlib.metadata.Distribution,
                "_read_files_egginfo_installed",
                _MISSING,
            )
            read_files_egginfo_sources_descriptor = inspect.getattr_static(
                importlib.metadata.Distribution,
                "_read_files_egginfo_sources",
                _MISSING,
            )
            path_distribution_read_text_descriptor = inspect.getattr_static(
                importlib.metadata.PathDistribution, "read_text", _MISSING
            )
            path_distribution_locate_file_descriptor = inspect.getattr_static(
                importlib.metadata.PathDistribution, "locate_file", _MISSING
            )
            package_path_locate_descriptor = inspect.getattr_static(
                importlib.metadata.PackagePath, "locate", _MISSING
            )
            identities_match = (
                importlib.metadata.packages_distributions is _PACKAGES_DISTRIBUTIONS_API
                and importlib.metadata.distributions is _DISTRIBUTIONS_API
                and path_finder_descriptor is _DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR
                and importlib.metadata.Distribution is _DISTRIBUTION_CLASS
                and inspect.getattr_static(importlib.metadata.Distribution, "discover")
                is _DISTRIBUTION_DISCOVER
                and inspect.getattr_static(importlib.metadata.Distribution, "_discover_resolvers")
                is _DISTRIBUTION_DISCOVER_RESOLVERS
                and importlib.metadata.DistributionFinder is _DISTRIBUTION_FINDER_CLASS
                and importlib.metadata.DistributionFinder.Context is _DISTRIBUTION_CONTEXT_CLASS
                and importlib.metadata.MetadataPathFinder is _METADATA_PATH_FINDER_CLASS
                and inspect.getattr_static(
                    importlib.metadata.MetadataPathFinder, "find_distributions"
                )
                is _METADATA_PATH_FINDER_FIND_DISTRIBUTIONS
                and importlib.metadata.PathDistribution is _PATH_DISTRIBUTION_CLASS
                and distribution_files is _DISTRIBUTION_FILES
                and inspect.getattr_static(importlib.metadata.PathDistribution, "files")
                is _DISTRIBUTION_FILES
                and read_files_distinfo_descriptor is _READ_FILES_DISTINFO_DESCRIPTOR
                and read_files_egginfo_installed_descriptor
                is _READ_FILES_EGGINFO_INSTALLED_DESCRIPTOR
                and read_files_egginfo_sources_descriptor is _READ_FILES_EGGINFO_SOURCES_DESCRIPTOR
                and path_distribution_read_text_descriptor
                is _PATH_DISTRIBUTION_READ_TEXT_DESCRIPTOR
                and path_distribution_locate_file_descriptor
                is _PATH_DISTRIBUTION_LOCATE_FILE_DESCRIPTOR
                and importlib.metadata.PackagePath is _PACKAGE_PATH
                and package_path_locate_descriptor is _PACKAGE_PATH_LOCATE_DESCRIPTOR
                and importlib.metadata.FileHash is _FILE_HASH
                and importlib.metadata._top_level_declared is _TOP_LEVEL_DECLARED
                and importlib.metadata._top_level_inferred is _TOP_LEVEL_INFERRED
                and importlib.metadata.collections.defaultdict is _DEFAULTDICT
                and importlib.metadata.itertools.chain is _ITERTOOLS_CHAIN
                and importlib.metadata.starmap is _STARMAP
                and importlib.metadata.csv.reader is _CSV_READER
                and importlib.metadata.always_iterable is _ALWAYS_ITERABLE
                and importlib.metadata.pass_none is _PASS_NONE
                and importlib.metadata.inspect.getmodulename is _GETMODULENAME
            )
            if not identities_match:
                return False
            functions_match = (
                _function_matches(
                    importlib.metadata.packages_distributions,
                    _PACKAGES_DISTRIBUTIONS_FINGERPRINT,
                )
                and _function_matches(importlib.metadata.distributions, _DISTRIBUTIONS_FINGERPRINT)
                and _function_matches(
                    _descriptor_function(path_finder_descriptor),
                    _DEFAULT_DISTRIBUTION_RESOLVER_FINGERPRINT,
                )
                and _function_matches(
                    inspect.getattr_static(importlib.metadata.Distribution, "discover").__func__,
                    _DISTRIBUTION_DISCOVER_FINGERPRINT,
                )
                and _function_matches(
                    inspect.getattr_static(
                        importlib.metadata.Distribution, "_discover_resolvers"
                    ).__func__,
                    _DISTRIBUTION_DISCOVER_RESOLVERS_FINGERPRINT,
                )
                and _function_matches(
                    inspect.getattr_static(
                        importlib.metadata.MetadataPathFinder, "find_distributions"
                    ).__func__,
                    _METADATA_PATH_FINDER_FIND_DISTRIBUTIONS_FINGERPRINT,
                )
                and _function_matches(
                    distribution_files.fget,
                    _DISTRIBUTION_FILES_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(read_files_distinfo_descriptor),
                    _READ_FILES_DISTINFO_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(read_files_egginfo_installed_descriptor),
                    _READ_FILES_EGGINFO_INSTALLED_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(read_files_egginfo_sources_descriptor),
                    _READ_FILES_EGGINFO_SOURCES_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(path_distribution_read_text_descriptor),
                    _PATH_DISTRIBUTION_READ_TEXT_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(path_distribution_locate_file_descriptor),
                    _PATH_DISTRIBUTION_LOCATE_FILE_FINGERPRINT,
                )
                and _function_matches(
                    _descriptor_function(package_path_locate_descriptor),
                    _PACKAGE_PATH_LOCATE_FINGERPRINT,
                )
                and _function_matches(
                    importlib.metadata._top_level_declared,
                    _TOP_LEVEL_DECLARED_FINGERPRINT,
                )
                and _function_matches(
                    importlib.metadata._top_level_inferred,
                    _TOP_LEVEL_INFERRED_FINGERPRINT,
                )
                and _function_matches(
                    importlib.metadata.always_iterable,
                    _ALWAYS_ITERABLE_FINGERPRINT,
                )
                and _function_matches(
                    importlib.metadata.pass_none,
                    _PASS_NONE_FINGERPRINT,
                )
                and _function_matches(
                    importlib.metadata.inspect.getmodulename,
                    _GETMODULENAME_FINGERPRINT,
                )
            )
            return (
                functions_match
                and _facade().CapabilityCatalog._stock_meta_path_resolvers_supported()
            )
        except Exception:  # noqa: BLE001 - unsupported metadata machinery uses public fallback
            return False

    @staticmethod
    def _stock_meta_path_resolvers_supported():
        resolver_count = 0
        for finder in sys.meta_path:
            descriptor = inspect.getattr_static(finder, "find_distributions", _MISSING)
            if descriptor is _MISSING:
                owner = type(finder)
                if isinstance(finder, type):
                    if (
                        inspect.getattr_static(owner, "__getattribute__", None)
                        is not type.__getattribute__
                        or inspect.getattr_static(owner, "__getattr__", None) is not None
                    ):
                        return False
                elif (
                    inspect.getattr_static(owner, "__getattribute__", None)
                    is not object.__getattribute__
                    or inspect.getattr_static(owner, "__getattr__", None) is not None
                ):
                    return False
                continue
            if (
                finder is not importlib.machinery.PathFinder
                or descriptor is not _DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR
            ):
                return False
            resolver_count += 1
        return resolver_count == 1

    @staticmethod
    def _project_installed_module_distributions(requested, *, require_stock=False):
        """Build a fresh stdlib-equivalent projection without statting unrelated RECORD paths."""

        projected = {}
        catalog_cls = _facade().CapabilityCatalog
        for distribution in importlib.metadata.distributions():
            if require_stock and type(distribution) is not _PATH_DISTRIBUTION_CLASS:
                raise CapabilityError(
                    "依赖元数据发现器返回未知发行包类型",
                    "dependency_inventory_changed",
                    503,
                )
            declared = list(importlib.metadata._top_level_declared(distribution))
            if declared:
                # The stdlib reads Name for every declared top-level package,
                # including packages outside the requested projection.
                name = distribution.metadata["Name"]
                matches = [module for module in declared if module in requested]
            else:
                matches = set()
                unrelated_paths = []
                rows = (
                    distribution._read_files_distinfo()
                    or distribution._read_files_egginfo_installed()
                    or distribution._read_files_egginfo_sources()
                )
                if rows is None:
                    continue
                for row in csv.reader(rows):
                    path = catalog_cls._metadata_package_path(distribution, *row)
                    module = path.parts[0] if len(path.parts) > 1 else inspect.getmodulename(path)
                    if module not in requested:
                        if module is not None and "." not in module:
                            unrelated_paths.append(path)
                        continue
                    if path.locate().exists():
                        matches.add(module)
                if matches:
                    name = distribution.metadata["Name"]
                elif unrelated_paths:
                    try:
                        distribution.metadata["Name"]
                    except Exception:
                        # Only propagate an unrelated metadata error when the
                        # stdlib would have found an importable installed file.
                        if any(path.locate().exists() for path in unrelated_paths):
                            raise
            if not matches:
                continue
            for module in matches:
                projected.setdefault(module, []).append(name)
        return projected

    @staticmethod
    def _metadata_package_path(distribution, name, hash_value=None, size_value=None):
        """Mirror Distribution.files row construction, including malformed-row failures."""

        path = importlib.metadata.PackagePath(name)
        path.hash = importlib.metadata.FileHash(hash_value) if hash_value else None
        path.size = int(size_value) if size_value else None
        path.dist = distribution
        return path
