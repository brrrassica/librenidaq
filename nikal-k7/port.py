import re, pathlib
p = pathlib.Path("nikal.c"); s = p.read_text()

def sub(pat, rep, s, flags=0):
    new, n = re.subn(pat, rep, s, flags=flags)
    return new, n

# 1) MAX_ORDER -> MAX_PAGE_ORDER fallback (kernel 7.x renamed it)
s = s.replace(
"""#ifdef MAX_ORDER
#define nNIKAL1400_kMaxOrder MAX_ORDER
#else
#error ("MAX_ORDER not defined, but is required.");
#endif""",
"""#if defined(MAX_ORDER)
#define nNIKAL1400_kMaxOrder MAX_ORDER
#elif defined(MAX_PAGE_ORDER)
#define nNIKAL1400_kMaxOrder MAX_PAGE_ORDER
#else
#error ("MAX_ORDER/MAX_PAGE_ORDER not defined, but is required.");
#endif""")

# 2) struct file_operations .ioctl removed in kernel 7.x -> .unlocked_ioctl wrapper
s = s.replace(".ioctl = nNIKAL100_ioctl,", ".unlocked_ioctl = nNIKAL100_unlocked_ioctl_k7,")
s = s.replace(
"static int nNIKAL100_ioctl(nLinux_inode *the_inode, nLinux_fileHandle *filePtr, unsigned int command, unsigned long param);",
"static int nNIKAL100_ioctl(nLinux_inode *the_inode, nLinux_fileHandle *filePtr, unsigned int command, unsigned long param);\n"
"static long nNIKAL100_unlocked_ioctl_k7(nLinux_fileHandle *filePtr, unsigned int command, unsigned long param);")

# 3) PDE_DATA -> pde_data (kernel renamed)
s = s.replace("PDE_DATA(inode)", "pde_data(inode)")

# 4) strncpy removed in kernel 7.x -> strscpy
s = s.replace("return strncpy(dest, src, count);", "{ size_t r = strscpy(dest, src, count); (void)r; return dest; }")

# 5) page_cache_release -> put_page
s = s.replace("page_cache_release(", "put_page(")

# 6) pte_offset -> pte_offset_kernel ; pmd_offset cast
s = s.replace("pte_offset(", "pte_offset_kernel(")

# 7) mmap_sem -> mmap_lock (kernel renamed in 5.8+)
s = s.replace("mmap_sem", "mmap_lock")

# 8) vm_flags read-only -> vm_flags_set / vm_flags_clear (kernel 6.3+)
s = re.sub(r"(\w+)->vm_flags \|= ([^;]+);", lambda m: f"vm_flags_set({m.group(1)}, {m.group(2)});", s)

p.write_text(s)
print("patched")
