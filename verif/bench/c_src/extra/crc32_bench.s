	.file	"crc32_bench.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	crc32_compute
	.type	crc32_compute, @function
crc32_compute:
	ble	a1,zero,.L7
	mv	a2,a0
	add	a1,a0,a1
	li	a0,-1
	li	a3,-306675712
	addi	a3,a3,800
	j	.L6
.L3:
	srli	a0,a0,1
.L4:
	addi	a5,a5,-1
	beq	a5,zero,.L10
.L5:
	andi	a4,a0,1
	beq	a4,zero,.L3
	srli	a0,a0,1
	xor	a0,a0,a3
	j	.L4
.L10:
	addi	a2,a2,1
	beq	a2,a1,.L2
.L6:
	lbu	a5,0(a2)
	xor	a0,a0,a5
	li	a5,8
	j	.L5
.L7:
	li	a0,-1
.L2:
	not	a0,a0
	ret
	.size	crc32_compute, .-crc32_compute
	.align	2
	.globl	bench
	.type	bench, @function
bench:
	addi	sp,sp,-16
	sw	ra,12(sp)
	sw	s0,8(sp)
	lui	a4,%hi(.LANCHOR0)
	addi	a4,a4,%lo(.LANCHOR0)
	li	a5,0
	li	a3,1024
.L12:
	sb	a5,0(a4)
	addi	a5,a5,1
	addi	a4,a4,1
	bne	a5,a3,.L12
	lui	a0,%hi(.LANCHOR0)
	addi	s0,a0,%lo(.LANCHOR0)
	li	a1,1024
	addi	a0,a0,%lo(.LANCHOR0)
	call	crc32_compute
	sw	a0,1024(s0)
	li	a0,0
	lw	ra,12(sp)
	lw	s0,8(sp)
	addi	sp,sp,16
	jr	ra
	.size	bench, .-bench
	.globl	crc_result
	.globl	buf
	.bss
	.align	2
	.set	.LANCHOR0,. + 0
	.type	buf, @object
	.size	buf, 1024
buf:
	.zero	1024
	.type	crc_result, @object
	.size	crc_result, 4
crc_result:
	.zero	4
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
