/* 位置无关扁平镜像的内存布局；链接基址固定 0x1000，触发器加载时套用基址重定位。 */
ENTRY(stub_entry)
SECTIONS
{
  . = 0x1000;
  .text : { *(.text) *(.text.*) }
  .rdata : { *(.rdata) *(.rdata.*) *(.rodata) *(.rodata.*) }
  .data : { *(.data) *(.data.*) }
  .bss : { *(.bss) *(.bss.*) *(COMMON) }
  /DISCARD/ : { *(.rdata$zzz) *(.comment) *(.note*) *(.idata*) }
}
