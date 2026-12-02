/* 由 script/build_trigger.py 自动生成，请勿手改。
 *
 * 补丁点来自 backup/original/HoshiMemo_HD.exe 校验 + 文件偏移到 RVA 换算；
 * 两处缺一不可，见 doc/03-engine-mechanics.md 3.2。
 */
#ifndef TRIGGER_PATCHES_H
#define TRIGGER_PATCHES_H

#define TRIGGER_NAME    "HoshiMemo HD CN Trigger"
#define TRIGGER_VERSION "1.0"
#define TARGET_EXE      "HoshiMemo_HD.exe"
#define TARGET_EXE_W    L"HoshiMemo_HD.exe"

typedef struct {
    unsigned long rva;      /* 相对 ImageBase */
    unsigned char expect;   /* 原始字节，不匹配即中止 */
    unsigned char patch;    /* 替换字节（等长） */
    const char   *desc;
} TriggerPatch;

static const TriggerPatch PATCH_TABLE[] = {
    {0x4D0DFUL, 0xA4, 0xA8, "codepage getter 932->936"},   /* 文件 0x4C4DF */
    {0x2D22EUL, 0x80, 0x86, "CreateFontA charset -> GB2312"},   /* 文件 0x2C62E */
    {0x44364UL, 0x80, 0x86, "EnumFontFamiliesExA lfCharSet -> GB2312"},   /* 文件 0x43764 */
};

#define NPATCH ((int)(sizeof(PATCH_TABLE) / sizeof(PATCH_TABLE[0])))

#endif /* TRIGGER_PATCHES_H */
