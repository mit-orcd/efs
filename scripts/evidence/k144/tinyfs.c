/* tinyfs SOURCE MOUNTPOINT -f: a FUSE file system with one read-only file "f" holding SOURCE's bytes, direct I/O on
 * every open unless TINYFS_BUFFERED is set. The control of fork_other.py: fork_read.py's trials without efs. */
#define FUSE_USE_VERSION 312
#include <fuse.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

static char data[1 << 20];
static size_t len;

static int tiny_getattr(const char *path, struct stat *st, struct fuse_file_info *fi)
{
	(void)fi;
	memset(st, 0, sizeof(*st));
	if (strcmp(path, "/") == 0) {
		st->st_mode = S_IFDIR | 0755;
		st->st_nlink = 2;
		return 0;
	}
	if (strcmp(path, "/f") != 0)
		return -ENOENT;
	st->st_mode = S_IFREG | 0444;
	st->st_nlink = 1;
	st->st_size = (off_t)len;
	return 0;
}

static int tiny_open(const char *path, struct fuse_file_info *fi)
{
	(void)path;
	fi->direct_io = getenv("TINYFS_BUFFERED") == NULL;
	return 0;
}

static int tiny_read(const char *path, char *buf, size_t size, off_t off, struct fuse_file_info *fi)
{
	(void)path;
	(void)fi;
	if ((size_t)off >= len)
		return 0;
	if (size > len - (size_t)off)
		size = len - (size_t)off;
	memcpy(buf, data + off, size);
	return (int)size;
}

static const struct fuse_operations ops = {
	.getattr = tiny_getattr,
	.open = tiny_open,
	.read = tiny_read,
};

int main(int argc, char **argv)
{
	FILE *f;

	if (argc < 3 || !(f = fopen(argv[1], "rb"))) {
		fprintf(stderr, "usage: tinyfs SOURCE MOUNTPOINT [-f]\n");
		return 2;
	}
	len = fread(data, 1, sizeof(data), f);
	fclose(f);
	argv[1] = argv[0];
	return fuse_main(argc - 1, argv + 1, &ops, NULL);
}
