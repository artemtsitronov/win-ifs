import threading
import calendar
import time
import sys
from winfspy import (
    FileSystem,
    BaseFileSystemOperations,
    FILE_ATTRIBUTE,
    NTStatusObjectNameNotFound,
    NTStatusEndOfFile,
)
from winfspy.plumbing.win32_filetime import filetime_now
from winfspy.plumbing.security_descriptor import SecurityDescriptor
from pymobiledevice3.lockdown import create_using_usbmux
from pymobiledevice3.services.afc import AfcService
from pymobiledevice3.services.house_arrest import HouseArrestService
from pymobiledevice3.services.installation_proxy import InstallationProxyService
from pymobiledevice3.usbmux import list_devices


def dt_to_filetime(dt):
    if dt is None:
        return filetime_now()
    ts = calendar.timegm(dt.timetuple())
    return int(ts * 10000000) + 116444736000000000


def make_dir_info():
    now = filetime_now()
    return {
        "file_attributes": FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY,
        "allocation_size": 0,
        "file_size": 0,
        "creation_time": now,
        "last_access_time": now,
        "last_write_time": now,
        "change_time": now,
        "index_number": 0,
    }


class AfcFileObj:
    def __init__(self, path, info):
        self.path = path
        is_dir = info.get("st_ifmt") == "S_IFDIR"
        self.attributes = (
            FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY
            if is_dir
            else FILE_ATTRIBUTE.FILE_ATTRIBUTE_NORMAL
        )
        self.file_size = int(info.get("st_size", 0))
        self.allocation_size = self.file_size
        self.creation_time = dt_to_filetime(info.get("st_birthtime"))
        self.last_access_time = dt_to_filetime(info.get("st_mtime"))
        self.last_write_time = dt_to_filetime(info.get("st_mtime"))
        self.change_time = dt_to_filetime(info.get("st_mtime"))
        self.index_number = 0

    def get_file_info(self):
        return {
            "file_attributes": self.attributes,
            "allocation_size": self.allocation_size,
            "file_size": self.file_size,
            "creation_time": self.creation_time,
            "last_access_time": self.last_access_time,
            "last_write_time": self.last_write_time,
            "change_time": self.change_time,
            "index_number": self.index_number,
        }


class OpenedObj:
    def __init__(self, file_obj=None, file_info=None, afc=None, is_virtual=False, vpath=None):
        self.file_obj = file_obj
        self.file_info = file_info
        self.afc = afc
        self.is_virtual = is_virtual
        self._vpath = vpath

    def get_file_info(self):
        if self.file_info:
            return self.file_info
        return self.file_obj.get_file_info()

    def __repr__(self):
        if self.file_obj:
            return f"OpenedObj:{self.file_obj.path}"
        return f"OpenedObj:virtual:{self._vpath}"


class iPadFS(BaseFileSystemOperations):

    IFSAPPS = "IFsApps"

    def __init__(self, lockdown):
        super().__init__()
        self.lockdown = lockdown
        self.afc = AfcService(lockdown)
        self._sd = SecurityDescriptor.from_string("O:BAG:BAD:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;WD)")
        self._lock = threading.Lock()
        self._house_arrest_cache = {}

        print("[FS] Scanning apps...")
        apps = InstallationProxyService(lockdown).get_apps()
        self._apps = {}
        for bundle_id, info in apps.items():
            if info.get("UIFileSharingEnabled"):
                name = info.get("CFBundleDisplayName") or info.get("CFBundleName") or bundle_id
                safe_name = name.replace("/", "-").replace("\\", "-").strip()
                self._apps[safe_name] = bundle_id
                print(f"  App: {safe_name}")

    def _get_app_afc(self, bundle_id):
        if bundle_id not in self._house_arrest_cache:
            fresh_lockdown = create_using_usbmux()
            ha = HouseArrestService(lockdown=fresh_lockdown, bundle_id=bundle_id, documents_only=True)
            self._house_arrest_cache[bundle_id] = ha
        return self._house_arrest_cache[bundle_id]

    def _parse_path(self, path):
        parts = [p for p in path.split("/") if p]
        if not parts:
            return self.afc, "/", False
        if parts[0] == self.IFSAPPS:
            if len(parts) == 1:
                return None, "/IFsApps", True
            app_name = parts[1]
            if app_name not in self._apps:
                raise FileNotFoundError(f"App {app_name} not found")
            if len(parts) == 2:
                return None, f"/IFsApps/{app_name}", True
            bundle_id = self._apps[app_name]
            rel = "/Documents/" + "/".join(parts[2:])
            afc = self._get_app_afc(bundle_id)
            return afc, rel, False
        return self.afc, path, False

    def _normalize(self, file_name):
        path = file_name.replace("\\", "/")
        return path if path else "/"

    def get_volume_info(self):
        return {
            "total_size": 64 * 1024 * 1024 * 1024,
            "free_size": 16 * 1024 * 1024 * 1024,
            "volume_label": "iPad",
        }

    def get_security_by_name(self, file_name):
        path = self._normalize(file_name)
        try:
            with self._lock:
                afc, rel, is_virtual = self._parse_path(path)
                if is_virtual:
                    return FILE_ATTRIBUTE.FILE_ATTRIBUTE_DIRECTORY, self._sd.handle, self._sd.size
                info = afc.stat(rel)
                file_obj = AfcFileObj(rel, info)
            return file_obj.attributes, self._sd.handle, self._sd.size
        except Exception:
            raise NTStatusObjectNameNotFound() from None

    def open(self, file_name, create_options, granted_access):
        path = self._normalize(file_name)
        try:
            with self._lock:
                afc, rel, is_virtual = self._parse_path(path)
                if is_virtual:
                    return OpenedObj(file_info=make_dir_info(), is_virtual=True, vpath=path)
                info = afc.stat(rel)
                file_obj = AfcFileObj(rel, info)
                return OpenedObj(file_obj=file_obj, afc=afc, vpath=path)
        except Exception:
            raise NTStatusObjectNameNotFound() from None

    def close(self, file_context):
        pass

    def get_file_info(self, file_context):
        return file_context.get_file_info()

    def read_directory(self, file_context, marker):
        entries = []
        if file_context.is_virtual:
            vpath = file_context._vpath or "/IFsApps"
            parts = [p for p in vpath.split("/") if p]
            if len(parts) == 1:
                for app_name in sorted(self._apps.keys()):
                    entries.append({"file_name": app_name, **make_dir_info()})
            elif len(parts) == 2:
                app_name = parts[1]
                if app_name in self._apps:
                    bundle_id = self._apps[app_name]
                    with self._lock:
                        try:
                            app_afc = self._get_app_afc(bundle_id)
                            names = app_afc.listdir("/Documents")
                            for name in names:
                                if name in (".", ".."):
                                    continue
                                try:
                                    child_info = app_afc.stat("/Documents/" + name)
                                    child_obj = AfcFileObj("/Documents/" + name, child_info)
                                    entries.append({"file_name": name, **child_obj.get_file_info()})
                                except Exception:
                                    pass
                        except Exception as e:
                            print(f"[DIR ERR] {app_name}: {e}")
        else:
            rel = file_context.file_obj.path
            afc = file_context.afc or self.afc
            with self._lock:
                try:
                    names = afc.listdir(rel)
                except Exception as e:
                    print(f"[DIR ERR] {rel}: {e}")
                    return []
                if rel == "/":
                    entries.append({"file_name": self.IFSAPPS, **make_dir_info()})
                for name in names:
                    if name in (".", ".."):
                        continue
                    child_path = ("" if rel == "/" else rel) + "/" + name
                    try:
                        child_info = afc.stat(child_path)
                        child_obj = AfcFileObj(child_path, child_info)
                        entries.append({"file_name": name, **child_obj.get_file_info()})
                    except Exception as e:
                        print(f"[DIR] skip {name}: {e}")

        entries = sorted(entries, key=lambda x: x["file_name"])
        if marker is None:
            return entries
        for i, entry in enumerate(entries):
            if entry["file_name"] == marker:
                return entries[i + 1:]
        return entries

    def get_dir_info_by_name(self, file_context, file_name):
        if file_context.is_virtual:
            return {"file_name": file_name, **make_dir_info()}
        if file_context.file_obj and file_context.file_obj.path == "/":
            if file_name == self.IFSAPPS:
                return {"file_name": file_name, **make_dir_info()}
        afc = file_context.afc or self.afc
        base = file_context.file_obj.path if file_context.file_obj else "/"
        path = ("" if base == "/" else base) + "/" + file_name
        try:
            with self._lock:
                info = afc.stat(path)
            child_obj = AfcFileObj(path, info)
            return {"file_name": file_name, **child_obj.get_file_info()}
        except Exception:
            raise NTStatusObjectNameNotFound() from None

    def get_security(self, file_context):
        return self._sd

    def read(self, file_context, offset, length):
        afc = file_context.afc or self.afc
        path = file_context.file_obj.path
        try:
            with self._lock:
                data = afc.get_file_contents(path)
            chunk = data[offset:offset + length]
            if not chunk:
                raise NTStatusEndOfFile()
            return chunk
        except NTStatusEndOfFile:
            raise
        except Exception as e:
            print(f"[READ ERR] {path}: {e}")
            raise NTStatusEndOfFile() from None


# ─── Service / hotplug manager ────────────────────────────────────────────────

MOUNT_POINT = "X:"


def is_device_connected():
    try:
        return len(list_devices()) > 0
    except Exception:
        return False


def mount(fs_holder):
    """Try to mount the iPad. Returns FileSystem or None."""
    try:
        print("[SVC] Device found — connecting...")
        lockdown = create_using_usbmux()
        operations = iPadFS(lockdown)
        fs = FileSystem(
            MOUNT_POINT,
            operations,
            sector_size=512,
            sectors_per_allocation_unit=1,
            volume_creation_time=filetime_now(),
            volume_serial_number=0,
            file_info_timeout=1000,
            case_sensitive_search=1,
            case_preserved_names=1,
            unicode_on_disk=1,
            persistent_acls=1,
            post_cleanup_when_modified_only=1,
            um_file_context_is_user_context2=1,
            file_system_name="iPadFS",
            reject_irp_prior_to_transact0=False,
            prefix="",
            debug=False,
        )
        fs.start()
        print(f"[SVC] Mounted as {MOUNT_POINT} ✓")
        return fs
    except Exception as e:
        print(f"[SVC] Mount failed: {e}")
        return None


def unmount(fs):
    try:
        fs.stop()
        print("[SVC] Unmounted.")
    except Exception as e:
        print(f"[SVC] Unmount error: {e}")


def service_loop():
    print("[SVC] iPadFS service started. Waiting for device...")
    fs = None
    mounted = False

    while True:
        connected = is_device_connected()

        if connected and not mounted:
            fs = mount(fs)
            if fs:
                mounted = True

        elif not connected and mounted:
            print("[SVC] Device disconnected — unmounting...")
            if fs:
                unmount(fs)
                fs = None
            mounted = False
            print("[SVC] Waiting for device...")

        time.sleep(2)


if __name__ == "__main__":
    try:
        service_loop()
    except KeyboardInterrupt:
        print("\n[SVC] Stopped.")
        sys.exit(0)