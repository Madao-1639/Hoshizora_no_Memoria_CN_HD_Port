/* 由 script/build_trigger.py 自动生成，请勿手改。
 *
 * 补丁点来自 backup/cn/HoshiMemo_HD.exe 校验 + 文件偏移到 RVA 换算；
 * 前两处缺一不可，见 doc/03-engine-mechanics.md 3.2；PostInit 挂点见 doc/06。
 */
#ifndef TRIGGER_PATCHES_H
#define TRIGGER_PATCHES_H

#define TRIGGER_NAME    "HoshiMemo CN HD Port"
#define TRIGGER_VERSION "1.2"
#define TARGET_EXE      "HoshiMemo_HD.exe"
#define TARGET_EXE_W    L"HoshiMemo_HD.exe"
#define POSTINIT_CALL_RVA    0x3F795UL
#define POSTINIT_DISP_RVA    0x3F796UL
#define POSTINIT_ORIG_DISP   0xFFFF9586UL
#define POSTINIT_TARGET_RVA  0x38D20UL

typedef struct {
    unsigned long rva;      /* 相对 ImageBase */
    const unsigned char *expect;  /* 原始字节，不匹配即中止 */
    const unsigned char *patch;   /* 替换字节（与 expect 等长） */
    int len;                /* 字节数 */
    const char   *desc;
} TriggerPatch;

static const TriggerPatch PATCH_TABLE[] = {
    {0x4D0DFUL, (const unsigned char *)"\xa4", (const unsigned char *)"\xa8", 1, "codepage getter 932->936"},   /* 文件 0x4C4DF */
    {0x2D22EUL, (const unsigned char *)"\x80", (const unsigned char *)"\x86", 1, "CreateFontA charset -> GB2312"},   /* 文件 0x2C62E */
    {0x44364UL, (const unsigned char *)"\x80", (const unsigned char *)"\x86", 1, "EnumFontFamiliesExA lfCharSet -> GB2312"},   /* 文件 0x43764 */
    {0x5DBB4UL, (const unsigned char *)"*.h\x63\x62\x00\x00\x00", (const unsigned char *)"s\x63n.h\x63\x62\x00", 8, "script pattern *.hcb -> scn.hcb"},   /* 文件 0x5C5B4 */
    {0x43B3AUL, (const unsigned char *)"`\xe5\x45\x00", (const unsigned char *)"h\xe5G\x00", 4, "enum font filter: compare CHINESE_GB2312"},   /* 文件 0x42F3A */
};

#define NPATCH ((int)(sizeof(PATCH_TABLE) / sizeof(PATCH_TABLE[0])))

/* 常量数据：写进节内零填充区，expect 必须全零（构建期已校验） */
typedef struct {
    unsigned long rva;      /* 相对 ImageBase */
    const unsigned char *blob;    /* 写入内容（含结尾 NUL） */
    int len;                /* 字节数 */
    const char   *desc;
} TriggerData;

static const TriggerData DATA_TABLE[] = {
    {0x7E568UL, (const unsigned char *)"\x43HIN\x45S\x45_G\x42\x32\x33\x31\x32\x00", 15, ".rdata 零填充区：字体枚举比较串 CHINESE_GB2312"},   /* 文件 0x7CF68 */
};

#define NDATA ((int)(sizeof(DATA_TABLE) / sizeof(DATA_TABLE[0])))

#endif /* TRIGGER_PATCHES_H */
