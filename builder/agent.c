/*
 * Frankenstein overlay agent: the first real userspace layer in the image.
 *
 * Runs as a child of PID 1 during the QEMU smoke boot. Reads the overlay
 * units the builder generated from the validated specification
 * (/etc/frankenstein/services.d/*.unit, modules.d/*.conf), verifies each
 * unit file is present and non-empty, and prints one line per unit plus
 * OVERLAY_OK with counts. This proves the spec-to-image overlay path in a
 * real boot; it does not claim packages are installed or kernel modules
 * are loaded (they are not, yet).
 *
 * Build: gcc -static -O2 -o frankenstein-agent agent.c
 */
#include <dirent.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

static int scan_dir(const char *dir, const char *suffix, const char *tag) {
    DIR *d = opendir(dir);
    if (!d) {
        printf("%s_DIR_MISSING %s\n", tag, dir);
        return -1;
    }
    int count = 0;
    struct dirent *e;
    /* Collect names first for deterministic output order. */
    char names[128][128];
    int n = 0;
    size_t slen = strlen(suffix);
    while ((e = readdir(d)) != NULL && n < 128) {
        size_t len = strlen(e->d_name);
        if (len > slen && strcmp(e->d_name + len - slen, suffix) == 0) {
            snprintf(names[n], sizeof(names[n]), "%s", e->d_name);
            n++;
        }
    }
    closedir(d);
    for (int i = 0; i < n; i++)
        for (int j = i + 1; j < n; j++)
            if (strcmp(names[i], names[j]) > 0) {
                char tmp[128];
                memcpy(tmp, names[i], sizeof(tmp));
                memcpy(names[i], names[j], sizeof(tmp));
                memcpy(names[j], tmp, sizeof(tmp));
            }
    for (int i = 0; i < n; i++) {
        char path[512];
        snprintf(path, sizeof(path), "%s/%s", dir, names[i]);
        struct stat st;
        if (stat(path, &st) != 0 || st.st_size == 0) {
            printf("%s_BAD %s\n", tag, names[i]);
            continue;
        }
        names[i][strlen(names[i]) - slen] = '\0';
        printf("%s_OK %s\n", tag, names[i]);
        count++;
    }
    return count;
}

int main(void) {
    int services = scan_dir("/etc/frankenstein/services.d", ".unit", "SERVICE");
    int modules = scan_dir("/etc/frankenstein/modules.d", ".conf", "MODULE_PLAN");
    if (services < 0 || modules < 0) {
        printf("OVERLAY_FAIL\n");
        return 1;
    }
    printf("OVERLAY_OK services=%d modules=%d\n", services, modules);
    fflush(stdout);
    return 0;
}
