	.file	"md5_driver.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	calloc_beebs
	.type	calloc_beebs, @function
calloc_beebs:
	mul	a4,a0,a1
	lui	a5,%hi(.LANCHOR0)
	addi	a5,a5,%lo(.LANCHOR0)
	lw	a3,0(a5)
	addi	a0,a5,4
	add	a0,a0,a3
	add	a3,a3,a4
	sw	a3,0(a5)
	beq	a4,zero,.L1
	mv	a5,a0
	add	a4,a4,a0
.L3:
	sb	zero,0(a5)
	addi	a5,a5,1
	bne	a5,a4,.L3
.L1:
	ret
	.size	calloc_beebs, .-calloc_beebs
	.align	2
	.globl	free_beebs
	.type	free_beebs, @function
free_beebs:
	ret
	.size	free_beebs, .-free_beebs
	.align	2
	.globl	bench
	.type	bench, @function
bench:
	addi	sp,sp,-1024
	sw	ra,1020(sp)
	addi	a4,sp,8
	li	a5,0
	li	a3,1000
.L7:
	sb	a5,0(a4)
	addi	a5,a5,1
	addi	a4,a4,1
	bne	a5,a3,.L7
	li	a1,1000
	addi	a0,sp,8
	call	md5
	li	a0,0
	lw	ra,1020(sp)
	addi	sp,sp,1024
	jr	ra
	.size	bench, .-bench
	.bss
	.align	2
	.set	.LANCHOR0,. + 0
	.type	heap_top, @object
	.size	heap_top, 4
heap_top:
	.zero	4
	.type	heap, @object
	.size	heap, 1200
heap:
	.zero	1200
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
