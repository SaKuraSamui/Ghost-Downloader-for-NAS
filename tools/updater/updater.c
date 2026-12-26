/*
 * Ghost Downloader NAS standalone POSIX C11 updater.
 *
 * Usage:  updater <appPID> <appDir> <appExe> [patchOrStagedDir [version]]
 * Exit:   0 ok, 1 patch, 2 rename, 3 timeout, 4 launch, 5 args
 *
 * Environment:
 *   GD_UPDATER_LOG_DIR    Directory for updater.log (preferred, avoids locking appDir)
 *   GD_UPDATER_START_ARG  Optional single argument passed to <appExe> (e.g. "start")
 */

#ifdef __linux__
    #define _GNU_SOURCE
#endif

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <ftw.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifdef __APPLE__
    #include <mach-o/dyld.h>
#endif

extern char **environ;

#define PATH_BUF 4096

enum {
    EXIT_OK            = 0,
    EXIT_PATCH_FAILED  = 1,
    EXIT_RENAME_FAILED = 2,
    EXIT_WAIT_TIMEOUT  = 3,
    EXIT_LAUNCH_FAILED = 4,
    EXIT_BAD_ARGS      = 5,
};

static FILE *g_log = NULL;
static char g_logPath[PATH_BUF];

static void stripTrailingSlashes(char *path) {
    size_t len = strlen(path);
    while (len > 1 && path[len - 1] == '/') {
        path[--len] = '\0';
    }
}

static void toDirname(char *path) {
    char *sep = strrchr(path, '/');
    if (sep) {
        if (sep == path) {
            path[1] = '\0';
        } else {
            *sep = '\0';
        }
    } else {
        path[0] = '\0';
    }
}

static int hasDir(const char *dir) {
    struct stat st;
    return dir && dir[0] && stat(dir, &st) == 0 && S_ISDIR(st.st_mode);
}

static int hasFile(const char *path) {
    struct stat st;
    return path && path[0] && stat(path, &st) == 0 && S_ISREG(st.st_mode);
}

static void openLog(void) {
    if (g_log) {
        fclose(g_log);
        g_log = NULL;
    }

    const char *envLogDir = getenv("GD_UPDATER_LOG_DIR");
    if (envLogDir && envLogDir[0] == '/') {
        mkdir(envLogDir, 0755);
        int n = snprintf(g_logPath, sizeof(g_logPath), "%s/updater.log", envLogDir);
        if (n > 0 && (size_t)n < sizeof(g_logPath)) {
            g_log = fopen(g_logPath, "a");
            if (g_log) return;
        }
    }

    const char *xdg = getenv("XDG_DATA_HOME");
    char dir[PATH_BUF];
    int dn = 0;
    if (xdg && xdg[0] == '/') {
        dn = snprintf(dir, sizeof(dir), "%s", xdg);
    } else {
        const char *home = getenv("HOME");
        if (!home || home[0] != '/') {
            struct passwd pw, *result = NULL;
            char pwBuf[4096];
            if (getpwuid_r(getuid(), &pw, pwBuf, sizeof(pwBuf), &result) != 0 || !result)
                return;
            home = result->pw_dir;
        }
        dn = snprintf(dir, sizeof(dir), "%s/.local/share", home);
    }
    if (dn <= 0 || (size_t)dn >= sizeof(dir)) return;

    mkdir(dir, 0755);
    char appLogDir[PATH_BUF];
    int an = snprintf(appLogDir, sizeof(appLogDir), "%s/GhostDownloader", dir);
    if (an <= 0 || (size_t)an >= sizeof(appLogDir)) return;
    mkdir(appLogDir, 0755);
    int ln = snprintf(g_logPath, sizeof(g_logPath), "%s/updater.log", appLogDir);
    if (ln <= 0 || (size_t)ln >= sizeof(g_logPath)) return;
    g_log = fopen(g_logPath, "a");
}

static void logMsg(const char *fmt, ...) {
    if (!g_log) return;

    time_t now = time(NULL);
    struct tm tbuf;
    struct tm *t = localtime_r(&now, &tbuf);
    if (t) {
        fprintf(g_log, "%04d-%02d-%02d %02d:%02d:%02d ",
                t->tm_year + 1900, t->tm_mon + 1, t->tm_mday,
                t->tm_hour, t->tm_min, t->tm_sec);
    }

    va_list ap;
    va_start(ap, fmt);
    vfprintf(g_log, fmt, ap);
    va_end(ap);

    fputc('\n', g_log);
    fflush(g_log);
}

static void closeLog(void) {
    if (!g_log) return;
    fclose(g_log);
    g_log = NULL;
}

static void findExeDir(char *buf, size_t len) {
#ifdef __APPLE__
    uint32_t size = (uint32_t)len;
    if (_NSGetExecutablePath(buf, &size) != 0) {
        buf[0] = '\0';
        return;
    }
#else
    ssize_t n = readlink("/proc/self/exe", buf, len - 1);
    if (n > 0) {
        buf[n] = '\0';
    } else {
        buf[0] = '\0';
        return;
    }
#endif
    toDirname(buf);
}

static int waitForProcessExit(unsigned long pid, int timeoutMs) {
    if (pid == 0) return 0;
    for (int elapsed = 0; elapsed < timeoutMs; elapsed += 100) {
        if (kill((pid_t)pid, 0) != 0 && errno == ESRCH) return 0;
        usleep(100 * 1000);
    }
    return -1;
}

static int deletePathCb(const char *path, const struct stat *sb, int t, struct FTW *f) {
    (void)sb;
    (void)t;
    (void)f;
    return remove(path);
}

static void deleteDir(const char *dir) {
    if (!dir || !dir[0]) return;
    nftw(dir, deletePathCb, 64, FTW_DEPTH | FTW_PHYS);
}

static int copyFile(const char *from, const char *to, mode_t mode) {
    FILE *in = fopen(from, "rb");
    if (!in) return -1;
    FILE *out = fopen(to, "wb");
    if (!out) {
        fclose(in);
        return -1;
    }
    char buf[65536];
    size_t n;
    int ok = 1;
    while ((n = fread(buf, 1, sizeof(buf), in)) > 0) {
        if (fwrite(buf, 1, n, out) != n) {
            ok = 0;
            break;
        }
    }
    if (ferror(in)) ok = 0;
    if (ok && fchmod(fileno(out), mode & 0777) != 0) ok = 0;
    fclose(in);
    if (fclose(out) != 0) ok = 0;
    if (!ok) {
        remove(to);
        return -1;
    }
    return 0;
}

static int copyDir(const char *from, const char *to) {
    struct stat st;
    if (stat(from, &st) != 0) return -1;
    if (mkdir(to, st.st_mode & 0777) != 0 && errno != EEXIST)
        return -1;

    DIR *d = opendir(from);
    if (!d) return -1;
    struct dirent *ent;
    while ((ent = readdir(d)) != NULL) {
        if (strcmp(ent->d_name, ".") == 0 || strcmp(ent->d_name, "..") == 0)
            continue;
        char fromChild[PATH_BUF], toChild[PATH_BUF];
        int n1 = snprintf(fromChild, sizeof(fromChild), "%s/%s", from, ent->d_name);
        int n2 = snprintf(toChild, sizeof(toChild), "%s/%s", to, ent->d_name);
        if (n1 < 0 || n1 >= (int)sizeof(fromChild) || n2 < 0 || n2 >= (int)sizeof(toChild)) {
            closedir(d);
            return -1;
        }
        if (lstat(fromChild, &st) != 0) {
            closedir(d);
            return -1;
        }
        if (S_ISLNK(st.st_mode)) {
            char target[PATH_BUF];
            ssize_t linkLen = readlink(fromChild, target, sizeof(target) - 1);
            if (linkLen < 0 || (size_t)linkLen >= sizeof(target) - 1) {
                closedir(d);
                return -1;
            }
            target[linkLen] = '\0';
            if (symlink(target, toChild) != 0) {
                closedir(d);
                return -1;
            }
        } else if (S_ISDIR(st.st_mode)) {
            if (copyDir(fromChild, toChild) != 0) {
                closedir(d);
                return -1;
            }
        } else if (S_ISREG(st.st_mode)) {
            if (copyFile(fromChild, toChild, st.st_mode) != 0) {
                closedir(d);
                return -1;
            }
        }
    }
    closedir(d);
    return 0;
}

/* On failure, `from` is unchanged and `to` does not exist. */
static int moveDir(const char *from, const char *to) {
    if (rename(from, to) == 0) return 0;
    if (errno == EXDEV) {
        logMsg("cross-device, copying \"%s\" -> \"%s\"", from, to);
        if (copyDir(from, to) != 0) {
            logMsg("copy failed: %s", strerror(errno));
            deleteDir(to);
            return -1;
        }
        deleteDir(from);
        return 0;
    }
    logMsg("rename \"%s\" -> \"%s\" failed: %s", from, to, strerror(errno));
    return -1;
}

static int runHpatchz(const char *dir, const char *oldDir,
                      const char *patchFile, const char *newDir) {
    char hpatchz[PATH_BUF];
    int hn = snprintf(hpatchz, sizeof(hpatchz), "%s/hpatchz", dir);
    if (hn <= 0 || (size_t)hn >= sizeof(hpatchz)) return -1;

    logMsg("running: %s -f \"%s\" \"%s\" \"%s\"", hpatchz, oldDir, patchFile, newDir);

    posix_spawn_file_actions_t actions;
    posix_spawn_file_actions_init(&actions);
    if (g_log) {
        int fd = fileno(g_log);
        posix_spawn_file_actions_adddup2(&actions, fd, STDOUT_FILENO);
        posix_spawn_file_actions_adddup2(&actions, fd, STDERR_FILENO);
    }

    pid_t child;
    char *argv[] = {hpatchz, "-f", (char *)oldDir, (char *)patchFile, (char *)newDir, NULL};
    int err = posix_spawn(&child, hpatchz, &actions, NULL, argv, environ);
    posix_spawn_file_actions_destroy(&actions);
    if (err != 0) {
        logMsg("posix_spawn hpatchz failed: %s", strerror(err));
        return -1;
    }

    int status = 0;
    if (waitpid(child, &status, 0) == -1) return -1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : -1;
}

#if defined(__APPLE__) || defined(__linux__)
static int swapDirs(const char *a, const char *b) {
#ifdef __APPLE__
    return renamex_np(a, b, RENAME_SWAP);
#else
    return renameat2(AT_FDCWD, a, AT_FDCWD, b, RENAME_EXCHANGE);
#endif
}
#endif

static int installDir(const char *appDir, const char *newDir, const char *backupDir) {
    if (!hasDir(newDir)) return -1;

    int swapOk = 0;
#if defined(__APPLE__) || defined(__linux__)
    if (swapDirs(newDir, appDir) == 0) {
        /* After atomic exchange, newDir holds the previous appDir tree. */
        if (rename(newDir, backupDir) != 0) {
            logMsg("rename old tree to backup failed (%s), deleting leftover", strerror(errno));
            deleteDir(newDir);
        }
        swapOk = 1;
    } else {
        logMsg("atomic swap failed (%s), falling back to two-step move", strerror(errno));
    }
#endif
    if (!swapOk) {
        if (moveDir(appDir, backupDir) != 0)
            return -1;
        if (moveDir(newDir, appDir) != 0) {
            moveDir(backupDir, appDir);
            return -1;
        }
    }
    return 0;
}

static void rollbackDir(const char *appDir, const char *newDir, const char *backupDir) {
    if (!hasDir(backupDir)) return;

#if defined(__APPLE__) || defined(__linux__)
    if (swapDirs(backupDir, appDir) == 0) {
        deleteDir(backupDir);
        return;
    }
#endif
    if (moveDir(appDir, newDir) == 0) {
        if (moveDir(backupDir, appDir) == 0) {
            deleteDir(newDir);
        } else {
            moveDir(newDir, appDir);
        }
    }
}

static int startApp(const char *exe) {
    const char *startArg = getenv("GD_UPDATER_START_ARG");
    pid_t child;
    int err;
    if (startArg && startArg[0]) {
        char *argv[] = {(char *)exe, (char *)startArg, NULL};
        err = posix_spawn(&child, exe, NULL, NULL, argv, environ);
    } else {
        char *argv[] = {(char *)exe, NULL};
        err = posix_spawn(&child, exe, NULL, NULL, argv, environ);
    }
    if (err != 0) {
        logMsg("posix_spawn \"%s\" failed: %s", exe, strerror(err));
        return -1;
    }
    return 0;
}

int main(int argc, char *argv[]) {
    if (argc < 4 || argc > 6) {
        fprintf(stderr, "usage: updater <appPID> <appDir> <appExe> [patchOrStagedDir [version]]\n");
        return EXIT_BAD_ARGS;
    }

    unsigned long appPid = strtoul(argv[1], NULL, 10);
    char appDir[PATH_BUF];
    snprintf(appDir, sizeof(appDir), "%s", argv[2]);
    stripTrailingSlashes(appDir);

    const char *appExe = argv[3];
    const char *patchOrStaged = argc >= 5 ? argv[4] : NULL;
    const char *version = argc >= 6 ? argv[5] : NULL;

    char newDir[PATH_BUF], backupDir[PATH_BUF], updaterDir[PATH_BUF];
    int nn = snprintf(newDir, sizeof(newDir), "%s_new", appDir);
    int bn = snprintf(backupDir, sizeof(backupDir), "%s_backup", appDir);
    if (nn <= 0 || (size_t)nn >= sizeof(newDir) || bn <= 0 || (size_t)bn >= sizeof(backupDir)) {
        fprintf(stderr, "appDir path too long\n");
        return EXIT_BAD_ARGS;
    }
    findExeDir(updaterDir, sizeof(updaterDir));

    openLog();
    logMsg("Ghost Downloader NAS updater started: pid=%lu appDir=\"%s\" exe=\"%s\" src=\"%s\" ver=\"%s\"",
           appPid, appDir, appExe, patchOrStaged ? patchOrStaged : "(full)",
           version ? version : "");

    logMsg("waiting for pid %lu to exit ...", appPid);
    if (waitForProcessExit(appPid, 30000) != 0) {
        logMsg("timeout waiting for pid %lu", appPid);
        closeLog();
        return EXIT_WAIT_TIMEOUT;
    }
    logMsg("target process exited");

    deleteDir(backupDir);

    int isStagedDir = patchOrStaged && hasDir(patchOrStaged);
    if (patchOrStaged) {
        if (isStagedDir) {
            deleteDir(newDir);
            logMsg("moving staged dir \"%s\" -> \"%s\"", patchOrStaged, newDir);
            if (hasDir(newDir) || moveDir(patchOrStaged, newDir) != 0) {
                logMsg("move staged dir failed");
                closeLog();
                startApp(appExe);
                return EXIT_RENAME_FAILED;
            }
        } else if (hasDir(newDir)) {
            logMsg("reusing existing \"%s\"", newDir);
        } else if (runHpatchz(updaterDir, appDir, patchOrStaged, newDir) != 0) {
            logMsg("hpatchz failed");
            deleteDir(newDir);
            remove(patchOrStaged);
            closeLog();
            startApp(appExe);
            return EXIT_PATCH_FAILED;
        } else {
            logMsg("patch applied");
        }
    }

    if (patchOrStaged && !isStagedDir) {
        remove(patchOrStaged);
        if (hasFile(patchOrStaged)) {
            logMsg("cannot delete patch file \"%s\"", patchOrStaged);
            closeLog();
            startApp(appExe);
            return EXIT_RENAME_FAILED;
        }
    }

    if (installDir(appDir, newDir, backupDir) != 0) {
        logMsg("install swap failed");
        closeLog();
        startApp(appExe);
        return EXIT_RENAME_FAILED;
    }
    logMsg("installed new tree");

    if (chdir(appDir) != 0) {
        logMsg("chdir \"%s\" failed: %s", appDir, strerror(errno));
    }

    logMsg("starting \"%s\"", appExe);
    if (startApp(appExe) != 0) {
        logMsg("launch failed, rolling back to backup");
        rollbackDir(appDir, newDir, backupDir);
        closeLog();
        return EXIT_LAUNCH_FAILED;
    }

    deleteDir(backupDir);
    logMsg("ok");
    closeLog();
    return EXIT_OK;
}
