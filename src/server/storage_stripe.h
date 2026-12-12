#ifndef EFS_STORAGE_STRIPE_H
#define EFS_STORAGE_STRIPE_H
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>

/* K350: is the XFS filesystem of device `dev` mounted with stripe alignment?
 * Read from the mount options: XFS_IOC_FSGEOMETRY still reports the stripe
 * unit under -o noalign, while the options then show noalign and no sunit.
 * Where one device is mounted more than once, the longest mount point over
 * `root` is taken. 1: striped (unit and width in KiB), 0: not, -1: the file is
 * unreadable or names no mount of the device. */
static inline int efs_xfs_stripe(const char *mountinfo, dev_t dev, const char *root,
                                 unsigned *sunit_kib, unsigned *swidth_kib)
{
    FILE *f = fopen(mountinfo, "re");
    if (!f) return -1;
    char line[4096];
    int result = -1;
    size_t best = 0;
    while (fgets(line, sizeof(line), f)) {
        unsigned maj, min;
        char point[2048], type[64], opts[1024];
        const char *sep = strstr(line, " - ");
        if (!sep || sscanf(line, "%*u %*u %u:%u %*s %2047s", &maj, &min, point) != 3 ||
            makedev(maj, min) != dev || sscanf(sep + 3, "%63s %*s %1023s", type, opts) != 2)
            continue;
        /* shortcut: an escaped mount point (\040) never matches as a prefix
         * and so counts as length 0; super options are per filesystem anyway. */
        size_t n = strlen(point);
        if (strncmp(root, point, n) || (n > 1 && root[n] && root[n] != '/')) n = 0;
        if (result >= 0 && n <= best) continue;
        best = n;
        result = 0;
        const char *su = strstr(opts, ",sunit="), *sw = strstr(opts, ",swidth=");
        unsigned u = 0, w = 0;
        /* mount options count 512-byte sectors */
        if (!strcmp(type, "xfs") && su && sw && sscanf(su, ",sunit=%u", &u) == 1 &&
            sscanf(sw, ",swidth=%u", &w) == 1 && u) {
            *sunit_kib = u / 2;
            *swidth_kib = w / 2;
            result = 1;
        }
    }
    fclose(f);
    return result;
}
#endif
