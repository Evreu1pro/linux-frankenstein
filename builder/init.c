/*
 * Frankenstein skeleton PID 1.
 *
 * Minimal init for the initramfs smoke test: mounts proc/sys/dev
 * (failures are non-fatal), prints the smoke marker plus the device/goal
 * summary from /etc/frankenstein/spec-summary.txt if present, then powers
 * off. If poweroff does not work, it pauses forever so the VM does not
 * panic-loop (the smoke harness kills it on timeout).
 *
 * Build: gcc -static -O2 -o init init.c
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/stat.h>
#include <sys/wait.h>

static void try_mount(const char *source, const char *target,
                      const char *fstype) {
    mkdir(target, 0555);
    if (mount(source, target, fstype, 0, NULL) != 0) {
        /* Non-fatal: the skeleton must still print the marker. */
        fprintf(stderr, "frankenstein: mount %s on %s failed (ignored)\n",
                fstype, target);
    }
}

static void print_spec_summary(void) {
    FILE *f = fopen("/etc/frankenstein/spec-summary.txt", "r");
    if (!f) {
        return;
    }
    char buf[512];
    while (fgets(buf, sizeof(buf), f) != NULL) {
        fputs(buf, stdout);
        if (buf[0] != '\0' && buf[strlen(buf) - 1] != '\n') {
            fputc('\n', stdout);
        }
    }
    fclose(f);
}

int main(void) {
    try_mount("proc", "/proc", "proc");
    try_mount("sysfs", "/sys", "sysfs");
    try_mount("devtmpfs", "/dev", "devtmpfs");

    printf("FRANKENSTEIN_SMOKE_OK\n");
    print_spec_summary();
    fflush(stdout);
    pid_t pid = fork();
    if (pid == 0) {
        execl("/usr/bin/frankenstein-agent", "frankenstein-agent", (char *)NULL);
        _exit(127);
    }
    if (pid > 0) {
        int status = 0;
        waitpid(pid, &status, 0);
        printf("AGENT_EXIT %d\n", WIFEXITED(status) ? WEXITSTATUS(status) : -1);
    }
    fflush(stdout);
    fflush(stderr);

    /* Real rootfs slice: if BusyBox boot script is present, hand over
     * to it (drivers, DHCP, shell, or test poweroff). It execs a shell
     * or powers off itself; if it ever exits, fall through to poweroff. */
    pid = fork();
    if (pid == 0) {
        execl("/bin/sh", "sh", "/etc/frankenstein/boot.sh", (char *)NULL);
        _exit(127);
    }
    if (pid > 0) {
        int status = 0;
        waitpid(pid, &status, 0);
        printf("BOOT_SH_EXIT %d\n",
               WIFEXITED(status) ? WEXITSTATUS(status) : -1);
        fflush(stdout);
    }

    sync();
    reboot(RB_POWER_OFF);

    /* Poweroff did not take effect: idle forever instead of exiting
     * (PID 1 exiting would panic the kernel). */
    for (;;) {
        pause();
    }
    return 0;
}
