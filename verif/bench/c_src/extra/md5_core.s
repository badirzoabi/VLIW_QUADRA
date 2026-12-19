	.file	"md5_core.c"
	.option nopic
	.attribute arch, "rv32i2p1_m2p0"
	.attribute unaligned_access, 0
	.attribute stack_align, 16
	.text
	.align	2
	.globl	md5
	.type	md5, @function
md5:
	addi	sp,sp,-576
	sw	ra,572(sp)
	sw	s0,568(sp)
	sw	s1,564(sp)
	sw	s2,560(sp)
	sw	s3,556(sp)
	mv	s3,a0
	mv	s2,a1
	lui	a5,%hi(.LANCHOR0)
	addi	a5,a5,%lo(.LANCHOR0)
	addi	a4,sp,272
	addi	a6,a5,256
.L2:
	lw	a0,0(a5)
	lw	a1,4(a5)
	lw	a2,8(a5)
	lw	a3,12(a5)
	sw	a0,0(a4)
	sw	a1,4(a4)
	sw	a2,8(a4)
	sw	a3,12(a4)
	addi	a5,a5,16
	addi	a4,a4,16
	bne	a5,a6,.L2
	lui	a3,%hi(.LANCHOR0)
	addi	a3,a3,%lo(.LANCHOR0)
	addi	a5,a3,256
	addi	a4,sp,16
	addi	a3,a3,512
.L3:
	lw	a6,0(a5)
	lw	a0,4(a5)
	lw	a1,8(a5)
	lw	a2,12(a5)
	sw	a6,0(a4)
	sw	a0,4(a4)
	sw	a1,8(a4)
	sw	a2,12(a4)
	addi	a5,a5,16
	addi	a4,a4,16
	bne	a5,a3,.L3
	lui	a5,%hi(.LANCHOR1)
	addi	a5,a5,%lo(.LANCHOR1)
	li	a4,1732583424
	addi	a4,a4,769
	sw	a4,0(a5)
	li	a4,-271732736
	addi	a4,a4,-1143
	sw	a4,4(a5)
	li	a4,-1732583424
	addi	a4,a4,-770
	sw	a4,8(a5)
	li	a4,271732736
	addi	a4,a4,1142
	sw	a4,12(a5)
	addi	a0,s2,8
	andi	a0,a0,-64
	addi	s1,a0,56
	li	a1,1
	addi	a0,a0,120
	call	calloc_beebs
	mv	s0,a0
	mv	a2,s2
	mv	a1,s3
	call	memcpy
	add	a5,s0,s2
	li	a4,-128
	sb	a4,0(a5)
	slli	s2,s2,3
	sw	s2,12(sp)
	li	a2,4
	addi	a1,sp,12
	add	a0,s0,s1
	call	memcpy
	ble	s1,zero,.L4
	sw	s4,552(sp)
	sw	s5,548(sp)
	sw	s6,544(sp)
	sw	s7,540(sp)
	sw	s8,536(sp)
	sw	s9,532(sp)
	li	s7,0
	lui	s2,%hi(.LANCHOR1)
	addi	s2,s2,%lo(.LANCHOR1)
	li	t0,15
	li	t2,31
	li	ra,47
	li	t6,64
	j	.L10
.L17:
	xor	a5,a1,a0
	and	a5,a5,a2
	xor	a5,a5,a0
	mv	a4,a3
	j	.L6
.L7:
	bgtu	a3,ra,.L8
	xor	a5,a2,a1
	xor	a5,a5,a0
	andi	a4,t3,15
.L6:
	slli	a4,a4,2
	add	a4,s0,a4
	add	a4,a4,t5
	lw	s9,0(a7)
	add	a5,a5,s9
	lw	a4,0(a4)
	add	a5,a5,a4
	add	a5,a5,s8
	lw	s8,0(a6)
	sll	a4,a5,s8
	neg	s8,s8
	srl	a5,a5,s8
	or	a5,a4,a5
	add	a5,a5,a2
	addi	a3,a3,1
	addi	a7,a7,4
	addi	a6,a6,4
	addi	t1,t1,5
	addi	t3,t3,3
	addi	t4,t4,7
	mv	s8,a0
	beq	a3,t6,.L16
	mv	a0,a1
	mv	a1,a2
	mv	a2,a5
.L9:
	bleu	a3,t0,.L17
	bgtu	a3,t2,.L7
	xor	a5,a2,a1
	and	a5,a5,a0
	xor	a5,a5,a1
	andi	a4,t1,15
	j	.L6
.L8:
	not	a5,a0
	or	a5,a5,a2
	xor	a5,a5,a1
	andi	a4,t4,15
	j	.L6
.L16:
	add	s6,s6,a0
	sw	s6,0(s2)
	add	s5,s5,a5
	sw	s5,4(s2)
	add	s4,s4,a2
	sw	s4,8(s2)
	add	s3,s3,a1
	sw	s3,12(s2)
	addi	s7,s7,64
	ble	s1,s7,.L18
.L10:
	mv	t5,s7
	lw	s6,0(s2)
	lw	s5,4(s2)
	lw	s4,8(s2)
	lw	s3,12(s2)
	addi	a7,sp,16
	addi	a6,sp,272
	mv	a0,s3
	mv	a1,s4
	mv	a2,s5
	mv	s8,s6
	li	t4,0
	li	t3,5
	li	t1,1
	li	a3,0
	j	.L9
.L18:
	lw	s4,552(sp)
	lw	s5,548(sp)
	lw	s6,544(sp)
	lw	s7,540(sp)
	lw	s8,536(sp)
	lw	s9,532(sp)
.L4:
	mv	a0,s0
	call	free_beebs
	lw	ra,572(sp)
	lw	s0,568(sp)
	lw	s1,564(sp)
	lw	s2,560(sp)
	lw	s3,556(sp)
	addi	sp,sp,576
	jr	ra
	.size	md5, .-md5
	.globl	h3
	.globl	h2
	.globl	h1
	.globl	h0
	.section	.rodata
	.align	2
	.set	.LANCHOR0,. + 0
.LC0:
	.word	7
	.word	12
	.word	17
	.word	22
	.word	7
	.word	12
	.word	17
	.word	22
	.word	7
	.word	12
	.word	17
	.word	22
	.word	7
	.word	12
	.word	17
	.word	22
	.word	5
	.word	9
	.word	14
	.word	20
	.word	5
	.word	9
	.word	14
	.word	20
	.word	5
	.word	9
	.word	14
	.word	20
	.word	5
	.word	9
	.word	14
	.word	20
	.word	4
	.word	11
	.word	16
	.word	23
	.word	4
	.word	11
	.word	16
	.word	23
	.word	4
	.word	11
	.word	16
	.word	23
	.word	4
	.word	11
	.word	16
	.word	23
	.word	6
	.word	10
	.word	15
	.word	21
	.word	6
	.word	10
	.word	15
	.word	21
	.word	6
	.word	10
	.word	15
	.word	21
	.word	6
	.word	10
	.word	15
	.word	21
.LC1:
	.word	-680876936
	.word	-389564586
	.word	606105819
	.word	-1044525330
	.word	-176418897
	.word	1200080426
	.word	-1473231341
	.word	-45705983
	.word	1770035416
	.word	-1958414417
	.word	-42063
	.word	-1990404162
	.word	1804603682
	.word	-40341101
	.word	-1502002290
	.word	1236535329
	.word	-165796510
	.word	-1069501632
	.word	643717713
	.word	-373897302
	.word	-701558691
	.word	38016083
	.word	-660478335
	.word	-405537848
	.word	568446438
	.word	-1019803690
	.word	-187363961
	.word	1163531501
	.word	-1444681467
	.word	-51403784
	.word	1735328473
	.word	-1926607734
	.word	-378558
	.word	-2022574463
	.word	1839030562
	.word	-35309556
	.word	-1530992060
	.word	1272893353
	.word	-155497632
	.word	-1094730640
	.word	681279174
	.word	-358537222
	.word	-722521979
	.word	76029189
	.word	-640364487
	.word	-421815835
	.word	530742520
	.word	-995338651
	.word	-198630844
	.word	1126891415
	.word	-1416354905
	.word	-57434055
	.word	1700485571
	.word	-1894986606
	.word	-1051523
	.word	-2054922799
	.word	1873313359
	.word	-30611744
	.word	-1560198380
	.word	1309151649
	.word	-145523070
	.word	-1120210379
	.word	718787259
	.word	-343485551
	.bss
	.align	2
	.set	.LANCHOR1,. + 0
	.type	h0, @object
	.size	h0, 4
h0:
	.zero	4
	.type	h1, @object
	.size	h1, 4
h1:
	.zero	4
	.type	h2, @object
	.size	h2, 4
h2:
	.zero	4
	.type	h3, @object
	.size	h3, 4
h3:
	.zero	4
	.ident	"GCC: (13.2.0-11ubuntu1+12) 13.2.0"
