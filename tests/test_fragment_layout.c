#include "efs/fragment_layout.h"

#include <assert.h>
#include <string.h>

static void test_name(void)
{
    const struct efs_fragment_name original = {
        .export_id = 0x01234567, .inode = UINT64_MAX, .chunk = UINT32_MAX,
        .slot = 2, .generation = UINT64_MAX,
        .checksum = {0, 1, 0x23, 0x45, 0x67, 0x89, 0xab, 0xff}
    };
    const char expected[] =
        "01234567.ffffffffffffffff.ffffffff.2.ffffffffffffffff.000123456789abff";
    struct efs_fragment_name decoded;
    char name[EFS_FRAGMENT_NAME_CAPACITY];

    assert(strlen(expected) == EFS_FRAGMENT_NAME_BYTES);
    assert(efs_fragment_name_encode(&original, name));
    assert(strcmp(name, expected) == 0);
    assert(efs_fragment_name_decode(name, &decoded));
    assert(decoded.export_id == original.export_id);
    assert(decoded.inode == original.inode);
    assert(decoded.chunk == original.chunk);
    assert(decoded.slot == original.slot);
    assert(decoded.generation == original.generation);
    assert(memcmp(decoded.checksum, original.checksum, sizeof(decoded.checksum)) == 0);

    name[9] = 'F';
    assert(!efs_fragment_name_decode(name, &decoded));
    name[9] = 'f';
    name[8] = '/';
    assert(!efs_fragment_name_decode(name, &decoded));
    name[8] = '.';
    name[35] = '3';
    assert(!efs_fragment_name_decode(name, &decoded));
    name[35] = '0';
    memset(name + 37, '0', 16);
    assert(!efs_fragment_name_decode(name, &decoded));
    assert(!efs_fragment_name_decode("01234567", &decoded));
    memcpy(name, expected, sizeof(expected));
    name[EFS_FRAGMENT_NAME_BYTES - 1] = '\0';
    assert(strlen(name) == 69);
    assert(!efs_fragment_name_decode(name, &decoded));
    assert(!efs_fragment_name_decode(
        "01234567.ffffffffffffffff.ffffffff.2.ffffffffffffffff.000123456789abff0",
        &decoded));
    decoded = original;
    decoded.generation = 0;
    assert(!efs_fragment_name_encode(&decoded, name));
    decoded = original;
    decoded.slot = 3;
    assert(!efs_fragment_name_encode(&decoded, name));
}

static void test_split(void)
{
    const struct {
        uint32_t logical, first, second, stored, total;
    } vectors[] = {
        {1, 1, 0, 4096, 8192},
        {4096, 4096, 0, 4096, 8192},
        {4097, 4097, 0, 8192, 16384},
        {65536, 65536, 0, 65536, 131072},
        {65537, 32769, 32768, 36864, 110592},
        {66560, 33280, 33280, 36864, 110592},
        {69632, 34816, 34816, 36864, 110592},
        {73728, 36864, 36864, 36864, 110592},
        {73729, 36865, 36864, 40960, 122880},
        {131072, 65536, 65536, 65536, 196608},
    };
    struct efs_fragment_split split;

    assert(!efs_fragment_split(0, &split));
    assert(!efs_fragment_split(131073, &split));
    assert(!efs_fragment_split(UINT32_MAX, &split));
    for (unsigned i = 0; i < sizeof(vectors) / sizeof(vectors[0]); ++i) {
        assert(efs_fragment_split(vectors[i].logical, &split));
        assert(split.data_offset[0] == 0);
        assert(split.data_offset[1] == (vectors[i].second ? vectors[i].first : 0));
        assert(split.data_length[0] == vectors[i].first);
        assert(split.data_length[1] == vectors[i].second);
        assert(split.stored_length == vectors[i].stored);
        assert(split.stored_length * (split.data_length[1] ? 3 : 2) == vectors[i].total);
    }
}

int main(void)
{
    test_name();
    test_split();
    return 0;
}
