#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bản chụp Metabase Dư từ GUI. Python 3.9+, chỉ dùng thư viện chuẩn.

Không có tham số: kiểm tra gói offline, không kết nối hoặc thay đổi Metabase.
  python Metabase_Du_Dashborad.py --verify
  python Metabase_Du_Dashborad.py --apply

Xác thực: METABASE_SESSION, METABASE_API_KEY hoặc
METABASE_ADMIN_EMAIL + METABASE_ADMIN_PASSWORD (được hỏi nếu thiếu).
URL: METABASE_URL (mặc định http://127.0.0.1:3000).
--apply khôi phục cấu hình đã chụp, có thể ghi đè chỉnh sửa GUI sau ngày xuất.
Không tạo kết nối database, không xuất dữ liệu Gold và không chạy lại pipeline.
"""
import argparse
import base64
import copy
import datetime
import getpass
import hashlib
import json
import os
import re
import sys
import zlib
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PAYLOAD_SHA256 = 'ef1941976599ebc45c9903557e08cb17d1b3b2313db7b2b87b58dedcea5c6e7d'
PAYLOAD = """
c-rlKjc?q@mFK@gXfd(mmFOx~6<Ku731nN7(Z-fNmYfg7L8H}bt9fp*rEa!tWir4ng1yCI5nyKrL9iGcb{u07WU_<gkOhLXa0qZR=KoOsl6$ZC
&1SdQA8fT`_F&|0)(5M|SMU9P^<Gtdvef9b+s%gOblj!epDa0hOSi@9l3PD$F5O<b|IHt@|MzEYr}fPrzj^KMYX|3VUpv~jG_Q4j`p=rz{pOG7
r~k{{Us_$-YxWvl=g_Za>26(X1Z8e(NBtA+;OxJ&SN-$1|KVvbTIX+n*I(7%eRh8OnWK4UuN&Hj>yNf~)^}F5Lr8pmpdCBfN88%**_YaG*V)@|
>Pw%(E$Y42Zl~Ve>n+{>iQiHqYAMw<?c?A^SPpCdH)wJD{Pce}(zhOH?ce;3cJJ&reQ0w3<oxuXT#aI<!`lA(KmJu~V@KaWb@*f7IeQI#$0x9R
_MdJGI(YUQ_nG?x2MT-IR{dZ#?2xwo=;@Pt8?~KBJL?Zt)6LM_cfUB$wTI`YzjpA!{@K%7XJ5iS-hHO-*3gd6-~L~%>zsY%?tgp8U2l0%qYEuR
KmDIt8~W{quc`-6SG}jt;Kz%zue8S5|ABA&-MZthLKDvZ3x46_e&hIc?>qI5wg>e$S~@(U!+IB<tk>+~)Bfq|(o1L0Yr(^M?!0R5L3+LKb!zp)
!}dw-xzqOZdEI_<b*WKrw3;=~YcJh)`|b8>Lc(f?ou1=Ab-KFb)pvu+@zplcZ&pgIsk>LhUw%E^&da6SMAfJM?KwYd)?Ptg9(+Gh5)rk$b^z^j
-2LDt$4;+bZ#zG$tCsYdp69210x4Y&l4^KA{O!w>f73muci65&%}ZYMmA5pa8YQA$9j?@l`pxc%f2rPWw47sjWVfH!+r1`SQS~UP1ECG2Ok2}p
DTD9BgzV<ccmD!%_78ong}J|g0e17I_LH6S(_cZsqki4}>GG{;q}(!AP?Uf2?q8y@mP%%R@_nfBA6>X7N<%7xSV@h%8oaW^3vt}G<2GwqQK|dy
I?mT?cAch5{B$*Zy>{aDauU2;YxK*N6TIAVns1Y2^J&n0Dy~fXX|nxB(0+qmnf4pW_Oqb<j9!`cvqbxa2%rC8^JUz6F^Ou!o9Le7wb4l40|Rl`
0$X4ZgX75ex@fcd+SBd(C5>~NCp&6pIx0)*=tt+LpKBgi&i*{RDw18bGF_!+SuYjLc5fd2jC#r<)Me;e!n7#hb#Q+AyM_j^<m*FdOFsu34!|t~
+r926{E|e4xzz!tsh_B9zjCy0UF+35-+ktWc<b@{lbx-NC$)#`J5M%$q&3b@e_Pj*zzjhbJS%Ga_3uB2N5&9<z5RVZfJ^76e^y5Kmxvq@P5EXu
VT}D68`wNo8Q?~$$&Ir=LB<X?Q#JYBXJ>B^gZ{FS#auzvX-Ig~hpHL~#TEgA+2-|!U?9QMN#1n<WVV&GsQk(SvLsy)<mv&kBpw#@ssS=al7Ltk
R}GLck^;mbAY=BGX@3e3hd7H{SEl_bKrH73h<7@NngF96!(xW|_k*R9I++5)_ME`5-^o@A5|`V}BoH>qynt}<G9x%#N*|+M^3)`$y4U0E<mC%6
;{Z2%owL`TcJ|tBX|Ev1#ei7Vh7jSG4ebB`Bvc1L@@)Vf)h(X6aFN)A-hw|ogtgG;JvGf2pv%K>HV`KQf2U>?zjhJRym3~wM!)BE4tm->LUc{l
()H&|TTmn+FW(L(VYRJCJGG6EpKktO{lUi8PKalt=}H(vzj3u)xHCW_NN98p4mx{|cd`IjmXXP@EWb)v_IeA^v$AGC;Te1@Xk99q`^k5qqtM;1
nuXmx`|@Nic$|?G9uH>|t_~ha;qh>Sj$R!+lEUL59Wt&8pI|gKK^@{Lc4hbkP2uqnD)B4BCukCnn<1a$gU!c`v%^5)JQyghpuD!H?15L3nxaYE
ZW@_>MxC2^M?q;rAJwc~*wMh0c!9M-lY(E$0)VlXJYjy6gIL)pFr~p%5g2S`vizjT6b(AfvxY`<gObo_UHcw<|AXf4_fO8g0t;E!qD}=y(>wdR
(bD#D25}yU%TEeGR~8dfT}wO_Y)w>-3_d_Ljhy$)QUz&P(2NQ)T}w?se+#F~PQP$8L^$c&8lUC^L&~o|FiZ;Qns&FI3O7j4K*w|C&)gpkgexRw
&N)VKAjUiPLqQ_10|2#$iR#_6FEOm(?eATDw{L&j2Uc_dVhk?`q%{*0f~4tH4DN6u+<{^pe4EL8<5<TT_*T6i&%}N|QLkcOEhQL{S3TWPoT+d3
L1SpU&iUKFxKYH2A14tA;CB&q{^Wi%(t=o)Jd_z{O3Wl@@MgX);?rqhk>^U}3+GClvX^F_ACWJhA92clT6s=HzGzOwDLX0if<Nrh;K-g8wwto;
c3$L%eF5NEkj5M2`Ww3;=u3(A8lb4imD}r}?fN3N5YODLU<QQ8i8vp!8ae~t{Q_}j!p^`ye{h4GN%vsZ_Fz(eNEePVKZ@_WX~XH?3``v4bX&@F
q0M^t+1a1aGM@eE5FN{3xMAWk8ros)Y_$6B{#=Zim`*^Gw9jOPjG3HT`z3?|U;ZsM2e$k{IXz4fLte;`P2a=sXXLT`Zl-vlC}zi|?`Jfa=Fr0=
aWF$fLXFv5v2+(7E3(%;dsEz6PubCwJ4a?aI!lu`1Y<%UU)G@-Q1)%r>r%RzM3`n2zE#4EQ@WP{e?>d>_AkEUDquOK^wN3{{2<@F)*7G$`U5dN
T{Nb_6v19H#wIrXVC<8I(>p)?y}$4wHq42TAZ2vH0H6Lr%{aw(L)!aofCOh>9Sj7B;qTAUw(qyz{jMIM2i1;)WaVJ4V~^q<PX4t0agIH~2((r(
@zd_8Wf|!;1nLKH<K%=0poaehXyPEc=_!At3S@f$g6CoE+1odBfe7Yw5-jr~1^7Zm3QXBUJ1<OtFIbqsbbVwbFGhebQjEZq9n1|Vy1;)oGnzPM
+l|~{Iyooj%ao00d68(!x-V|ye~Poy>6vMq7YU}h2~G0W^gO25YIgj&SwCnswgDj7dCSlS{0<nu@^kHbo%WuFO+0RD-DbN91{balt01!8*wdv!
3%%6y>ibQ<Gi_)0mUnW99XZ%NYU?WLmRrYLEny$km)lF*8xJ<_?P!O3quy@1d-ZPZq*?E3>)RUsyQ($xC>WsD=<GEyCAzYzZ9jdu{9O0C^}S~8
xZdtJYyIBd$}LLN2Q&Lu58$%);gd%XHK)<sZFcwdeds#8*Mqw2IgOwOuj47?;&xmI+M_*x=KkHI&8;D2_MC&-A-v7bo_44`+R~ou{;%4L=E<GI
#E%PWX>|Io*FDj?el^|ZVW*2C8C+KtcJ;)s0yPGYNNf0Y#!nF|YovcabAR~J#*+=Ls~>P%J?1+%EW&SS>s$A=s3-V3@7(zD#`=>R&s<HVg^&Ju
yYn(AxACLLkDly=MbmHf?#9j!H#WA^q`u0a$jtYiJbL<AyZd8}t{U2-C-*m=1V5H=d}IXamM?6+@a=;5p_6BnCD`xQ4_o+5nr;u$P&${eF-xc#
f@iP<_wn<c)atLCo^Ls70l3^rFs(4(tDJlYCZi0X1G-K_-7S{DB~VxcF1leFsN3xI+g=Tl>eyE`s=`j!f+ym*UUR>ReF@)wkmBnae0F=yz5Zbv
#Mx`^tp%zj=szZRy3W4i*4vq+!Hm65zuUlT{+D<t$BAp8Yx@W88oY>lFD@OGjEX#Wnjo;<=5u^J>IYo(bAPgg{aXwAhyUE#3_6L@(0u;9snk_1
FGtwpp3{ZS=C>x$VzqP+pTl!+b`QJoK$Xz6JG=EZeuL~FN)2yKjXto4xDLi?e*iW`CrCh4Gd}U#vDH6-@u)Q6i{?wW*@OEUx-bnQY(^|Y2yS!H
TtoNcfrI`@7zjG3{3EKq3-z7hcZ1^h=Box&vi73i^*TKVYFneaLAfBr|4S`2XFqFpJ8RFo^<X_W!IB`@&Ga?Pv<(*jg?@OQ!!?%5l+1vC!9X6=
U#a$RthI->R<~>-EV#KTxfBd+U;TJrwO_&``4k>XQbg0QaCK0IkCD~Y$ClxE@a7A0GJQyq2}C+sMM1ev6v+|p9n>AeC40x`$s@!%*`kbWCzA>b
_$c{St$`n45E@O_Tl??5NZ!Ir{cbyR1zxI?y#{E&Yi6$Pw(IVT;9C8-*#*3?2F7C_;}^_ak!G3CphVMQ0_i{Y9BJHZHk^Zcdzr~qxiYRyCNzD%
P^K~rD>Q*vrs^mtm&r0Yf_dM65F=zW%rR0tQ!UHLXDY3@fZAhfV4|DCqK3`5MQuqqdRvwDwYY8vx|d1FL<8l^iJ@B-%~!t!6**%ZR4^kF%|S8s
YY3Cm#NRyio1>$Z`ei1xNUfGY1xzV4+_X8drC}PJNh{F6lu-uO#<DHWgoM9VzVIhs?O0(yejR|odg^j2vm#zmoIH(bjG=vhWK2fPW!_`%f>Ami
=JPr(NbL${^}klErD81;u@-cQO~hAxxvRKJ#Z@Y<QgM}vt6Wd65@`8+fs7LKGEX3iQTc*$80IgJmqabf$YFH7Og<v1X$XpH%OH|r1xmwm!{(8S
rOdEQ7Aje4NCHYr7x{XY+7y&FH7PMcw!~aW3AKnIjD@P!1Uh1Z>{HOPoG=XIQmR%+OAt$Ewtzl>aWO89lf?T55~l5_XgPl~!+%fj_A<C(pVq7Q
k)4#sN_KsFKLb+o!_A$Kw7Tm8utXBET#ADQGgTgyE5S`xR<-?Z=cU(5N<;AK<JSx?b5(n={=H@Ob|3u!*vv9+tF*bZ37v(S;_gRW2P;vM07|mc
twmM%*C(n&^+^epFTpF?um(d9x9%@f0{ZDDHu_f7h&8$by;cI=IjJ2sJio%=A^5K)zS|xAvqt@g8&>fhqJCr2ckaLwT}XoWK^(5Ebd;~lzGxKZ
e7zRPm>Sg4DzE`E7(By@4PJRRI4&6kupt4UFd+e3NMWU@ppl@0!FLu@uRMriQEosj!C#EbC<IXo;pQCX2O!Hd0n-2!u_WgPE|?0apTR2XS5d!f
L;cLLsb8qmhv?BLH8=Yt+BB-5s6q`3l*j+#Hf7anlu%d}$0dMkM5m@@Nn}$d2T~+)uLh-A*9@VfgrH_+I_`0cdX+(eT;@k~;E_Ne4b$YDnn1fm
LA^>dpFHL_D7Z?^a$CoZ_fX4%Dm9n|#R*}CkT!BG-xbAmMtSmcX|ylixRmf@L|t+@)`8lO-CsijJTI|p`g`Gt^1<|wSh}sJ4<2lOxID^RwMs(B
4JDAl`3V(0TugeHtSEZX+U7QH)1=|+PUXnF>{Px*cY;ML!zOZsrG&X+K$SnN@`qKVs3JwzlN6<ueZE{~^Nc7ufqZ7GDJY|vV&ze$Z2K}2n@ujy
frc|vTvAYE4D_;T;x?a3CEMK8Q9mpHnSned2<c<MwRDW18&Jwrw*(Vh*p|(Ku&}wf&TL^>I_?jrIFteQLNb$^QUHrWD(LHEDJ<O}Q7|97GzJy#
@I{1%i|HsyEpJs3e91*f@t&e_NZ&-<DSfg-iao*5Z#QS@GXpH=xy^3UO>zNkawCR-k4Jei{5od6E-9$?nh+(wMmK0!*tJB3ZmG=cg6e`N-tFx5
8=mI*Ri-YgYQ4d0mr3eaSeK_a+Vx(~d5+di5vr4(*F3m$BN$SCm9FmeYW4m7ZgU@O;2pJ^K5h+Kc+}Bw+gh*DIcx@vN{`0e#@$h)KI4Dv0yt>y
B?s0`oOAeLZR_d7yBklIi#iJvL+1X*_B}P>fOY!=D3GMcWtbSK(Xh-8x}asjdxIbU?GEU+=!S_ZGWVVZznw9ktgv{6#TN&QPbiJSNF5@JacXY%
3FI)Ypr8~+1<H`YxHTCGj1vmWAMRnZcmina)__l8z%`LOyJ2QN)w-_hwyukeO#=<dnGO7n*@T(`$)2KtOee^qkOf*gRfG^jD1md?jOTJdgHdT?
*djHE6u5sxF%o#O=2YVByUjS!ZMFM^TEoS4CTx&n!nkQm(+*gl4Ww0dDfnDoxMaLjGcj>9;rNg|Pwl6YVt|R$?@Ho(GxU}XqkEIO&&K9~g~KN+
;#U#B1tfk+ez(ddWq4|A<<Pu>{BC4OD2}^(>)RVh?Y07DC$t^>fz@w3fFz=AY~5eck`8VhoUt<-^qhzTNP|8uy36x}%u%GtqX#Bg3+O+B%KLfs
y`RR|_=;NqOqfMX$xJGRG2Hvf6W&iU-1}(((6UV-Z2{S2QIsVMpe)?4G<0{e*xe}zg*zF-=5SNnjDtX_rHjhnS<SJ$xBkvZvkzMV7$xTym}nJX
R72r)fMJO;R{}<@8dwV$r4$!Qb8IckglT|80PQ0}2;^P<YCzDbfiF`KT?8!FG?Y^_kHZR^U^uB{(y|O%Si2fl`eWvLGG%@&s1!O6DJ{{tZ41k`
Z7M+5#w!3V-LN4k`iM*8wDBQA#L~9$9I5O!y@_>z`z=Rpv;VbQq8oE@f<W&9eBN2Uzq!4$xdqj@5t&&@Fj}9kRm8O-u2<G$IWQgb9kTGGE~~00
;&Lg$tq5I3=qf^25xR=dEfAsGMJe(Ih0!neaj+0$=|cB;pyEe5(W5*gicaoOkE$8ZtsWN3k=47-{>9oik*SEIJ!)mXyFE%S?sS(EECs}<PXqp!
=*YCJP$BzUtDrjOR;Y}nF-#Q`PNc9HlhQCuRmtpBF||`G`FN<AK@*3HncBJp)hrB~8Pp(LhUCv2s+Kb^v?Ru7#f(pC!NK=x(|kO({&tG~g#oL<
k-~TiN_d=HQq2`+e;;k%@(-B5t)&sJ)^*Ola`#umJNXB??82?I9EDm&tm~k^#?wPy5K_ZdPko(Zm@C}TUl5358quzbI9?{x%Z=|GO#v??b{}m|
!|8&@Xxt$`Z}fX!=b(4z9w9$J=y-QX+BF%u3L{Y-8VEXu+cK!EXjrO0)K-SZn1*e;wgIL=2Zx}MI5ju>1PCOqpdj{$3Y3A6<JM#_Mx0O_T`VFx
=DD~+R57I2Achnt2NqA_DABE=VWX@H6TN0(qQ>}PqRcdzB`h2Gkxc~+!$c|94U^c63K^aPpxXo&d!r9bg^ZdYRu&b&d8}NYn`sCO(sAV;XR_#?
Rz&2oED;5Y8gN(3mR7jU3Z<5AP@q>tnv8HEX}HabL3ESB-Ay5d0LXoL;i57oTDG>+#gixZ@hHsKj;0Qsd<9pugR?im62V>_{#-V%n%%CO5sS)&
ysO%-9^kDSYP)_fbhq79XfaH?(7ERKJIw<U?xbC9d;+msj6ht1izN3^F5w_aKFI=(lc2y@`yQrV$;_Q4lTJGic_O(}&_nVTsA`g_=^@n>ou<w&
Udoj9kd|hruZLv2>R??g7+B8?=6qQm$TX_(1kyWDPeHNGmMcSE2ileq)PeM?EuoZ_$0w(DucVE_Xj#p;SMrKZA*o}!S2D%QcCTbxIYeZ~cdv{I
{e9IFt_cfwRSbP8xvmtyNFf+6M(sr_6E15e)DkseGs9w5xW9+ET*rtVi6$l5y_TbSjye(EhnVOpK`+T9QE!Xs_qYh54<vwMLMXbLag7Yd(IwG6
wj>Yj@9On-yA#y>vgz!%ykxd+zujC=+&^9{+wSOCwiIz#W!GpIg$kKh$b1^y!*ph*{*yTt$1+m?UFJp&`O31G#K)P7R5rcL$MsDn^ilaaNPXPa
(PAIxD=hb7F&Sw_sPhP_k;#)ceVQIUCZCh9DS-@zIh@j2h8LW~^^~rqsQ)QdsuU+wx?NdMR66x)3oz3MgmW-fFe99~^Z$~j{xjyJ$5T-DqHxxX
5a$-2Ca`r(LC%&dHN<s@Fb||($6!}3(*Ko<Jp6L^pyB(SZjt#IRc!QhOps-G!6_zVf?CF$i}6d9Ib|5MYsl<Nkb1RYvti}R>jDAgYJ$6(;7(0&
8(BCoC;1ISTZ~CUTLxyYh6r+Az6+|DK%DccDk#x8MazqR$!ljuy7RJ3BH&qx8FPA^M#s)ZC(cecJ+6umpB|_2Ic+42Wf>;X(aV^<QpS1L3siED
Wq83U)NxSDn9A5MRi-Kq+BHNG2dP(lzK!Z>zEz4EF3o)-NMcX+y4sXIy_3P0=w110E<3SzJ1=MJqp9{)uXZV@_EjIU?k4MfymRB;qYppa*hnsY
iQR05T1=un*nGITqft^?tX>#gJ~9|@r|X=b{!?Fjx_y7FSiD4_@PY*5RZ9$Jw#0xe<~G$vwZh<iU131SU130U+cpT1QsSYmg0S#3R~xuKrvb6z
Oc&A$Hq|f<-IOwSO#z`)ng)}mEiJ)i;R9WBg)?{WX(FIm!n90N65Nl=3OCW97W9OgB>Y_3kwbze;O*`JyltJIey(}W*;oAv;8p;)0=U;4;6C1X
{CML@1#l~XTLIkJh1pjKw?eqZ4?;EsXHs&|(zY-Zl=OFvGjxi}S>xriKEUNt=cbv1Z@F%BN%44MlQPM0UG4Pn7EjQmw&}xLlj)|gC?~=)gygtA
tsif1>(a1k1a1kxG<0hu&~0OI^0wa5dKI#*kZpx*uRF4R^7QWA3fWf3wnDZuL$*?v6|k*<Z9!nmbSm&Ld12d@VH$%62r`|E;1K!XEWrUtYwNaY
+myi{+mwRO0?|f?6(XV)T(^Wx4Q6v94Z%pX>oIN=L+wk$u`IE<W<A_p^R_x4FmGec!`AuR*9Y3M16eO=Md{TAyw&EI)#jMfZjR~SIJx}h&J7&0
6#%UOXazuLcf@rCKq~-Rcy~g|g~=u7HW&|Xm^_Xhuq~Si6K4xm00FUeDotSv5lpfgLg*HywxH4+5=uarz?0K0%QmPbXA?>=xH}=$r2*&^{^!z4
z*E9>K~0Xcu$Ok`7vk{<r0xbFl~*9O0;v^9y-FaJS0J?lsTD|_o&Uc=sTE2s?*F$i!j+pi0SW)}p<8IHcmQe$CVY&_Y~8R-iwlv1P$iUxywsvh
n8YHpnL1@$=K>ExLgcKr;1fD!Dz4SA00o=j4t&hgEt3erEyKJtcq$?({{G`lM4=o}=)G_O7ku|(tAanbA3c3?Z=<&JXlMPwMDYOG3L@Ou14BLQ
9kIb=Z{1%WjWY41mN9{*k20@^^M5>F{pC5-`7k)iM=wlTz+L_-6SeRrYKpC1O=6%mQ0}|%JBz=Uwx~V4L3&-gfA!Mri<xU*K8jaRR2HVPFjv*W
1S<n73sYH`d0H4sDAU6Tk@yEo{3vhdl<*Fj-BbL_mu6<Hd>Z42GFK+1GBH=x!~`L_m5HfL%v?!~uyi}{{6^nd{JlI96Wky}V${`3vo11gU6iX9
7tV-yuOqnf0oa)io;!E`_Ups47R}7m!l>i81Ghr*JZ?AAjl+Djn7djkQ!SNwZ+AIbS<N}e9!5m&5#Eu*c*rr`fh0vohWn5Yu$@kB;`qC_zP*8G
cy9$qcnfU@e_(AJ4<LzX8(a5Rv|C$GA3WInP+>(Jq^o2l0EVD(MeVTRB~JxkY*1m24JyJu4uKSj<op5?z==c+1;IpIqC6;(XjKMCBvR%9Be<pG
3?QP2@GFbHmWCmM`qL0XUA!~|VUIu%t<+>_g&`^oQDKPpWFwghLsS@|!Vse|gy7LkMEI3OUrWOfLH%hAp)Ot)hA_#fS%_$+yTT6@eyH%nd$L_e
g&!*XP~nHs_(2LCH{nA35PoIR*V6DqP=6XfsEe0|A7~0c-1QIIjyLzx)*nB90-8cO$b09fpJ~C+xuj)iWq8u>flAw1zNxekbgtVuZtnS(b3u>4
_6=e&o0L8F`_7H<jV_}5co!9;H|+GikNbGd8+H0#`uz<%5GtE#RN+aEg38uY^c<*6xg0%w*V*56y(Z|#5vn+mY4lN0*>+~nfy$=O#mO9=`ozLh
pIE7<KC!`5pV+VibTUuBB$aFoQOO@|Yg><YY8xLv-TcA&gN?17_e3YV9k13r>O02>iM^|=nZqTjgGxF5Vy~rY&U=kR6!eg+7gscavK~@fL6x0f
x@^Tgq|F)iJtWs$;B~0PWvIkusY+Z9Dsg$aN<7|%Y<uU?lOLn1Rsntc&e?0t>z<$fv*x|~1y0Fzzxm_&>A&N*R<olWoWK3Er?t+$%u(l$l_u_<
z45hv>-_YW4JZ%VIu&}VW-k8v_n+haz8z}uUjIaE_s`#c?P{*7<_Lbg(Nl_iceb;4b=L*Wl$?af&R$?zbY*p5N(NH#-wP)C(#c1GBC2^E7sN7{
V!*Fe?CX_@ebu0I%P7UGm}4b%uju`2n+gwUIJ1<>kr9DZzIc{w)mQ<EtD|~NiD)d257&Q`nBI!#;o=D{oY}(oYBDS{&&f<Ls5xkLnE&Xa%Cq^Y
FX+MOOH2!DgI!F{<}Dx7TgPOLuB4*IPdX>@>|F4;d}%o*-y!jy7cn#}YqyK|4kP!w_(1D*wBz&BFC3)@qdhNP<>Y;sQnusnjS)PWMcE!B3C{CC
RWf}@kqO{avWkM3DN&@1jWTjbN-d|qg<%j|#Jw`i+&u_b<}=G9x+j|WP7jn(LH%)_5k)5s?T@P&E4n`_R(61Y+`ilx|2TOjQk%c$n<*JHh$I}3
9ySasTvsM^5zLf_Uol$G*6pcQlob@#FnG_uo!Z&W)`<lOf^$NJNie3*-`EWRKW-}*eJ*cKoe#nOFIsAAw>AR)HwgGE0#FfviU3puU_l7L5xsSk
AOO*09L@ob-d_%oeL58lsAxb%1M+2ZV65beW=^)z6-*$gIW-lO*TItIv4WgdW@I=gM`_#uvKdk`Nh}k1fx!g{4<%VMOx+5O+Kay9mJ`-o=|ONi
qz8tfGgC0mxrLkSQNjX#u!cMECHaAMY5YJ8;Rm=6#liXMuN{oj{SUX|2Ngf4_(8=F7KR_7hv0~=+*&>+KonMDrqFjCuU5!kfUn^w`a<7Z_AvOw
D*jOMhl)Ss%Vf@I$rsMtj2Bfhfw<<@RZwp8%9h6@a$A~_=iEG{dKye>;@O4()A0=N@Z4^$8{wAS!B<?<XXzH7AC(Ahr#uZ(7eI9wA;c0wT9K=P
nL3k+`YzAYU=A{gm;-pN`iVMD=2uQK>?qs^&r2N)Q4xuXNK{0kA`)d0i5oi!Z4`Mx&wh>S=axU+fepJ64AjGp3)m&(AInE{4G720fOurKx7=&C
y?SDM%RvuCL^hsoZGw=l!|Tau;e)VMs>jf@qymkancu=A8quS*pp{cJGvY)bJ9A(|3QPO_8UHMyS+b(|5mjucVnf%M4F%G;Y}hLkNMtZnhe~9W
KBUNG5*bxdTq46FB}rt|qCts_k_t<tv4|3B*tsGpE}fAlG<CihrZNmGG=U(d>L@6Q$ui|J?NrM$5}8UXERyEfemdaPrcH^kxn$guA+uhCUpfuA
^%}Ev7KHIp+tO`2hg}=GuncBdLQ27<i8U2F1<TBQ@=nDP(WzKSv2CAin>NuUCDN9Z6U&g{fvwcAbRxJNeJ*W3dD9wX+joK50%8mfZEdui^S6KL
Cu#BAsWlApcC#Ya6}hg+^?T-}1KOE)?gKVSnVu*g9hQ%$@*R<EAfT$sZ)i+>b29NvCPjz`eTAwzxFL=|zeJ*mQN`&3JYAqTm7b}4u_C7xIei~o
b(5aq5$T+fYkrcsMi!rV-A}Tju~z;h3YNY0C)vi_)j!D$C3@vJ6_zQaVBF?r7~p3xshdH7U-TXKWT6;yH$S&rct7Qr6BGu6Z4k+90d3}?Uk-=^
(=9u}J}#gNr3pVTB>a4s@bg&-Kc7_i`TT^RUnKl|9>OoEG;NDZVcY1MzUai8sgLa(Q~VRBcv1`3;SphQA&D)F$SqAxY~h?mJ`WpS6yBZAdT~Y5
gn6fH8#mNDReBEL-s#p33;9mxDsfa;hLnUeE^Nc%gp1H97>r3%r#w7gJ^qPvO56ky1r0sNsEy=3ag12Rv`nePNRd<$N~~arm|R$vt;?d38)c3b
UVOChk)wsrbhPlPMhl<wXyJuM3!lqqF)g6ff^!O5+2S-@Ky6S)3D-r4q7pyV;hZ3=oTzEgxs8^@J#n;f%P^ry%;JEjgbB?Lw>CE{$g5jLmrRrx
_cu6KaB&D=ZkaKvo-Qyjx7zVz1oNtyOSoWe`-evk=4LN(Ns^!z@DwgBL&f5SqYbV_hAH}vh)v@1q<KQN@P-PraSp?Xn1oU;r7%c1!VE^JZd)Y!
uuC0ce1ajyiw!Ye&Jg3X8Djjhh8Q1ji1GOiu{ENb%wQIyOj2R<Xwe^qcIZ}k(scAgo#7>fKF@7Ig8TWj$cDmFfE6}PNr(&={xN035;b0$|4<J4
5AOvBh2GX)!l>*%ueaNy;&$imO^jMqc@!&;V&zf1_8!GBsx=#|8a@SzHTAsaVKQDep|EBizZ*UF__Wo*HG~6Uy+)#$ae(oK?VL7>w@71GVwWT~
u*~q@S%&oPU^H(FY}NVO-?|GH)Voa0DvYuUqa5x#rJ@R>e1F3zjmh^hPX|s$KUgAmaT=~8M$XbDqa&#>4Bfyv1;H4%af?BJ{(!?}BI5aj`L9L%
X>6x_E)cvdb?gM5MF?-G0|hZR9?s~3fGc73>fPObw-@NIR|?zi)#_+%0K}MU)L1k44i!M{Zd3ZV#JWw$(x?9)HT1+i
"""

CARD_FIELDS = ('name', 'description', 'display', 'dataset_query',
               'visualization_settings', 'parameters', 'parameter_mappings',
               'result_metadata', 'cache_ttl', 'collection_position', 'type')
DASH_FIELDS = ('name', 'description', 'parameters', 'width', 'auto_apply_filters',
               'cache_ttl', 'collection_position')
DC_FIELDS = ('card_id', 'row', 'col', 'size_x', 'size_y', 'parameter_mappings',
             'visualization_settings', 'dashboard_tab_id', 'inline_parameters', 'action_id')


def pick(obj, fields):
    return {key: copy.deepcopy(obj[key]) for key in fields if key in obj}


def load_snapshot():
    raw = zlib.decompress(base64.b85decode(''.join(PAYLOAD.split())))
    if hashlib.sha256(raw).hexdigest() != PAYLOAD_SHA256:
        raise RuntimeError('Gói cấu hình bị thay đổi hoặc hỏng.')
    return json.loads(raw)


class API:
    def __init__(self, url):
        self.url = url.rstrip('/')
        self.headers = {'Content-Type': 'application/json'}
        if os.getenv('METABASE_API_KEY'):
            self.headers['X-API-Key'] = os.environ['METABASE_API_KEY']
        elif os.getenv('METABASE_SESSION'):
            self.headers['X-Metabase-Session'] = os.environ['METABASE_SESSION']
        else:
            email = os.getenv('METABASE_ADMIN_EMAIL') or input('Email Metabase: ').strip()
            password = os.getenv('METABASE_ADMIN_PASSWORD') or getpass.getpass('Mật khẩu Metabase: ')
            session = self.call('POST', 'session', {'username': email, 'password': password})
            self.headers['X-Metabase-Session'] = session['id']
        self.call('GET', 'user/current')

    def call(self, method, path, data=None):
        req = Request(self.url + '/api/' + path, headers=self.headers, method=method,
                      data=None if data is None else json.dumps(data, ensure_ascii=False).encode())
        try:
            with urlopen(req, timeout=120) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except HTTPError as exc:
            if exc.code == 404:
                raise LookupError(path) from exc
            raise RuntimeError('%s %s: HTTP %s: %s' %
                               (method, path, exc.code, exc.read().decode('utf-8', 'replace')[:700])) from exc


def listing(value):
    return value.get('data', []) if isinstance(value, dict) else value


def match_one(items, name, label):
    matches = [item for item in items if item.get('name') == name]
    if len(matches) > 1:
        raise RuntimeError('Trùng tên %s: %r; cần xử lý trước khi khôi phục.' % (label, name))
    return matches[0] if matches else None


def map_database(api, snapshot, override):
    databases = listing(api.call('GET', 'database'))
    result = {}
    for old in snapshot['databases']:
        if override is not None:
            if len(snapshot['databases']) != 1:
                raise RuntimeError('--database-id chỉ áp dụng với gói một database.')
            target = next((d for d in databases if d['id'] == override), None)
        else:
            target = match_one([d for d in databases if d.get('engine') == old['engine']], old['name'], 'database')
        if target is None or target.get('engine') != old['engine']:
            raise RuntimeError('Không tìm thấy database %r tương thích; dùng --database-id ID.' % old['name'])
        result[old['id']] = target['id']
    return result


def remap(value, cards, dashboards, databases):
    if isinstance(value, list):
        return [remap(v, cards, dashboards, databases) for v in value]
    if isinstance(value, dict):
        out = {}
        for key, val in value.items():
            mapping = cards if key in ('card_id', 'cardId', 'source_card_id') else dashboards if key in ('dashboard_id', 'dashboardId') else databases if key == 'database' else None
            if mapping is not None and isinstance(val, int):
                out[key] = mapping.get(val, val)
            else:
                out[key] = remap(val, cards, dashboards, databases)
        return out
    if isinstance(value, str):
        # Chỉ đổi ID ở đường dẫn điều hướng; giữ nguyên SQL và văn bản còn lại.
        value = re.sub(r'(/dashboard/)(\d+)(?!\d)', lambda m: m[1] + str(dashboards.get(int(m[2]), int(m[2]))), value)
        return re.sub(r'(/question/)(\d+)(?!\d)', lambda m: m[1] + str(cards.get(int(m[2]), int(m[2]))), value)
    return value


def card_body(card, cid, cmap, dmap, dbmap):
    out = pick(card, CARD_FIELDS)
    # Native SQL là nguyên văn của GUI, không sửa câu truy vấn.
    out['dataset_query']['database'] = dbmap[card['dataset_query']['database']]
    out['visualization_settings'] = remap(out.get('visualization_settings', {}), cmap, dmap, dbmap)
    out['parameters'] = remap(out.get('parameters', []), cmap, dmap, dbmap)
    out['parameter_mappings'] = remap(out.get('parameter_mappings', []), cmap, dmap, dbmap)
    out['collection_id'] = cid
    return out


def layout_for(dashboard, target, cmap, dmap, dbmap, apply):
    old_tabs = dashboard.get('tabs', [])
    live_tabs = target.get('tabs', []) if target else []
    tabmap = {}
    tabs = []
    for index, tab in enumerate(old_tabs):
        found = match_one(live_tabs, tab['name'], 'tab')
        if not found and not apply:
            raise RuntimeError('Thiếu tab: ' + tab['name'])
        identifier = found['id'] if found else -(index + 1)
        tabmap[tab['id']] = identifier
        tabs.append({'id': identifier, 'name': tab['name']})
    used = set()
    layout = []
    for index, dc in enumerate(dashboard['dashcards']):
        body = remap(pick(dc, DC_FIELDS), cmap, dmap, dbmap)
        body['dashboard_tab_id'] = tabmap.get(dc.get('dashboard_tab_id'))
        body['series'] = [{'id': cmap[s['id']]} for s in dc.get('series', [])]
        # Giữ nguyên dashcard ID trên instance hiện có khi vẫn đúng thẻ/tab.
        exact = next((x for x in (target or {}).get('dashcards', [])
                      if x['id'] == dc['id'] and x.get('card_id') == body.get('card_id')
                      and x.get('dashboard_tab_id') == body.get('dashboard_tab_id')), None)
        if exact is None:
            candidates = [x for x in (target or {}).get('dashcards', [])
                          if x['id'] not in used and x.get('card_id') == body.get('card_id')
                          and x.get('dashboard_tab_id') == body.get('dashboard_tab_id')
                          and (body.get('card_id') or x.get('visualization_settings') == body.get('visualization_settings'))]
            exact = candidates[0] if candidates else None
        body['id'] = exact['id'] if exact else -(1000 + index)
        used.add(body['id'])
        layout.append(body)
    return tabs, layout


def canonical_dc(dc):
    out = pick(dc, DC_FIELDS)
    out['series'] = [s['id'] for s in dc.get('series', [])]
    for key in ('inline_parameters', 'parameter_mappings'):
        out[key] = out.get(key) or []
    for key in ('dashboard_tab_id', 'action_id'):
        out[key] = out.get(key)
    return out


def verify(api, snapshot, cid, cmap, dmap, dbmap):
    issues = []
    collection = api.call('GET', 'collection/' + str(cid))
    for key in ('name', 'description'):
        if collection.get(key) != snapshot['collection'].get(key):
            issues.append('Collection: ' + key)
    for card in snapshot['cards']:
        actual = api.call('GET', 'card/' + str(cmap[card['id']]))
        expected = card_body(card, cid, cmap, dmap, dbmap)
        for key, value in expected.items():
            if actual.get(key) != value:
                issues.append('Question %s: %s' % (card['id'], key))
    for dashboard in snapshot['dashboards']:
        actual = api.call('GET', 'dashboard/' + str(dmap[dashboard['id']]))
        expected = remap(pick(dashboard, DASH_FIELDS), cmap, dmap, dbmap)
        expected['collection_id'] = cid
        for key, value in expected.items():
            if actual.get(key) != value:
                issues.append('Dashboard %s: %s' % (dashboard['id'], key))
        tabs, layout = layout_for(dashboard, actual, cmap, dmap, dbmap, False)
        if [t['name'] for t in actual.get('tabs', [])] != [t['name'] for t in tabs]:
            issues.append('Dashboard %s: tab order' % dashboard['id'])
        a = sorted((json.dumps(canonical_dc(dc), sort_keys=True, ensure_ascii=False) for dc in actual['dashcards']))
        b = sorted((json.dumps(canonical_dc(dc), sort_keys=True, ensure_ascii=False) for dc in layout))
        if a != b:
            issues.append('Dashboard %s: layout/text/chart overrides' % dashboard['id'])
    if issues:
        raise RuntimeError('Cấu hình khác bản chụp:\n  ' + '\n  '.join(issues))
    print('✓ Khớp bản chụp: 4 dashboards, 29 questions, SQL, text, tabs, layout và định dạng GUI.')


def restore(api, snapshot, dbmap, apply):
    collections = listing(api.call('GET', 'collection'))
    collection = match_one(collections, snapshot['collection']['name'], 'collection')
    if collection is None:
        if not apply:
            raise RuntimeError('Chưa có collection Dư.')
        collection = api.call('POST', 'collection', pick(snapshot['collection'], ('name', 'description')))
    cid = collection['id']
    items = listing(api.call('GET', 'collection/%s/items?limit=1000' % cid))
    cmap, dmap = {}, {}
    targets = {}
    # Tạo ID tất cả dashboard trước để ánh xạ liên kết chéo đúng ở instance mới.
    for dashboard in snapshot['dashboards']:
        target = match_one([i for i in items if i.get('model') == 'dashboard'], dashboard['name'], 'dashboard')
        if target is None:
            if not apply:
                raise RuntimeError('Thiếu dashboard: ' + dashboard['name'])
            target = api.call('POST', 'dashboard', {'name': dashboard['name'], 'description': dashboard.get('description'), 'collection_id': cid})
        dmap[dashboard['id']] = target['id']
        targets[dashboard['id']] = api.call('GET', 'dashboard/' + str(target['id']))
    for card in snapshot['cards']:
        target = match_one([i for i in items if i.get('model') in ('card', 'dataset')], card['name'], 'question')
        if target is None:
            if not apply:
                raise RuntimeError('Thiếu question: ' + card['name'])
            target = api.call('POST', 'card', card_body(card, cid, cmap, dmap, dbmap))
        cmap[card['id']] = target['id']
    if apply:
        api.call('PUT', 'collection/' + str(cid), pick(snapshot['collection'], ('name', 'description')))
        for card in snapshot['cards']:
            api.call('PUT', 'card/' + str(cmap[card['id']]), card_body(card, cid, cmap, dmap, dbmap))
        for dashboard in snapshot['dashboards']:
            tabs, layout = layout_for(dashboard, targets[dashboard['id']], cmap, dmap, dbmap, True)
            body = remap(pick(dashboard, DASH_FIELDS), cmap, dmap, dbmap)
            body.update(collection_id=cid, tabs=tabs, dashcards=layout)
            api.call('PUT', 'dashboard/' + str(dmap[dashboard['id']]), body)
    verify(api, snapshot, cid, cmap, dmap, dbmap)
    print('Dashboard chính: %s/dashboard/%s' % (api.url, dmap[5]))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--dry-run', action='store_true', help='Kiểm tra gói offline (mặc định).')
    modes.add_argument('--verify', action='store_true', help='Chỉ đọc cấu hình Metabase và đối chiếu bản chụp.')
    modes.add_argument('--apply', action='store_true', help='Tạo/khôi phục cấu hình đã chụp lên Metabase.')
    parser.add_argument('--url', default=os.getenv('METABASE_URL', 'http://127.0.0.1:3000'))
    parser.add_argument('--database-id', type=int, help='ID kết nối Trino đã có ở Metabase đích.')
    args = parser.parse_args()
    snapshot = load_snapshot()
    if not args.apply and not args.verify:
        print('Bản chụp GUI: ' + snapshot['exported_at'])
        print('4 dashboards / 29 questions; dashboard chính: Tổng quan → Điểm đổi chiều → Đối tác.')
        print('3 tabs; giữ nguyên SQL, Markdown, kích thước/vị trí, định dạng, liên kết và bộ lọc.')
        print('✓ Gói toàn vẹn. Không kết nối hoặc thay đổi Metabase. Dùng --verify hoặc --apply khi cần.')
        return
    api = API(args.url)
    dbmap = map_database(api, snapshot, args.database_id)
    restore(api, snapshot, dbmap, args.apply)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, LookupError, ValueError, OSError) as exc:
        print('LỖI: ' + str(exc), file=sys.stderr)
        sys.exit(1)
