// First executable after Popen. Inspect inherited descriptors before starting Python.
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
    if (argc < 3) return 2;
    char *end;
    long channel = strtol(argv[1], &end, 10);
    if (*end || channel < 3 || fcntl((int)channel, F_GETFD) == -1) return 2;
#ifdef __linux__
    DIR *dir = opendir("/proc/self/fd");
#else
    DIR *dir = opendir("/dev/fd");
#endif
    if (!dir) return 2;
    int observer = dirfd(dir);
    if (observer < 0) return 2;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (!entry) {
            if (errno) return 2;
            break;
        }
        long fd = strtol(entry->d_name, &end, 10);
        if (*end || fd < 3 || fd == channel || fd == observer) continue;
        // Some devfs implementations list unused slots. Check without opening them.
        if (fcntl((int)fd, F_GETFD) < 0) {
            if (errno == EBADF) continue;
            return 2;
        }
        fprintf(stderr, "unexpected inherited fd %ld\n", fd);
        return 3;
    }
    if (closedir(dir)) return 2;
    execv(argv[2], argv + 2);
    return 2;
}
