set pagination off
set confirm off
python
import gdb
import time

handlers = {}
calls = {}
admitted = 0

class End(gdb.FinishBreakpoint):
    def __init__(self, frame, name, key):
        super().__init__(frame, internal=True)
        self.silent = True
        self.name = name
        self.key = key

    def stop(self):
        start = calls.pop((self.key, self.name), None)
        if start is not None:
            print("A11_RETURN", self.key, self.name, time.monotonic_ns() - start)
        if self.name == "efs_fuse_fsync_ino":
            handlers.pop(self.key, None)
        return False

    def out_of_scope(self):
        print("A11_CENSORED", self.key, self.name)
        calls.pop((self.key, self.name), None)
        if self.name == "efs_fuse_fsync_ino":
            handlers.pop(self.key, None)

class Begin(gdb.Breakpoint):
    def __init__(self, name):
        super().__init__(name, internal=True)
        self.silent = True
        self.name = name

    def stop(self):
        global admitted
        key = gdb.selected_thread().ptid[1]
        if self.name == "efs_fuse_fsync_ino":
            if admitted >= 12:
                return False
            admitted += 1
            handlers[key] = admitted
        elif key not in handlers:
            return False
        calls[key, self.name] = time.monotonic_ns()
        End(gdb.newest_frame(), self.name, key)
        print("A11_ENTRY", key, handlers[key], self.name)
        return False

for symbol in ["efs_fuse_fsync_ino", "efs_append_flush_report", "efs_client_data_commit"]:
    Begin(symbol)
end
continue
