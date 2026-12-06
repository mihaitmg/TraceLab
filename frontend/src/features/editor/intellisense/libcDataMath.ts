/**
 * `<math.h>`: the C99 double functions (the `f` / `l` variants are omitted), the type-generic
 * classification and comparison macros (prototyped with `double`), and the constants, plus the
 * POSIX `M_PI` and `M_E`. Angles are in radians.
 */

import { constant, fn, type LibcSymbol, macro } from "./libcEntry";

const M = "math.h";
const generic = (name: string, prototype: string, doc: string): LibcSymbol => macro(M, name, `Type-generic macro: ${doc}`, prototype);

export const LIBC_MATH: readonly LibcSymbol[] = [
  // Trigonometric
  fn(M, "double sin(double x)", "Sine of x."),
  fn(M, "double cos(double x)", "Cosine of x."),
  fn(M, "double tan(double x)", "Tangent of x."),
  fn(M, "double asin(double x)", "Arc sine of x, in [-π/2, π/2]."),
  fn(M, "double acos(double x)", "Arc cosine of x, in [0, π]."),
  fn(M, "double atan(double x)", "Arc tangent of x, in [-π/2, π/2]."),
  fn(M, "double atan2(double y, double x)", "Arc tangent of y / x in [-π, π], using the signs to pick the quadrant."),
  // Hyperbolic
  fn(M, "double sinh(double x)", "Hyperbolic sine of x."),
  fn(M, "double cosh(double x)", "Hyperbolic cosine of x."),
  fn(M, "double tanh(double x)", "Hyperbolic tangent of x."),
  fn(M, "double asinh(double x)", "Inverse hyperbolic sine of x."),
  fn(M, "double acosh(double x)", "Inverse hyperbolic cosine of x, for x >= 1."),
  fn(M, "double atanh(double x)", "Inverse hyperbolic tangent of x, for -1 < x < 1."),
  // Exponential and logarithmic
  fn(M, "double exp(double x)", "e raised to the power x."),
  fn(M, "double exp2(double x)", "2 raised to the power x."),
  fn(M, "double expm1(double x)", "e^x - 1, accurate for x near zero."),
  fn(M, "double log(double x)", "Natural logarithm."),
  fn(M, "double log10(double x)", "Base-10 logarithm."),
  fn(M, "double log2(double x)", "Base-2 logarithm."),
  fn(M, "double log1p(double x)", "Natural logarithm of 1 + x, accurate for x near zero."),
  fn(M, "double logb(double x)", "Exponent of x as a double: floor(log2(|x|)) for binary floating point."),
  fn(M, "int ilogb(double x)", "Exponent of x as an int: floor(log2(|x|)) for binary floating point."),
  fn(M, "double frexp(double x, int *exp)", "Splits x into a fraction in [0.5, 1) returned and a power of 2 stored in *exp."),
  fn(M, "double ldexp(double x, int exp)", "x multiplied by 2 raised to the power exp."),
  fn(M, "double modf(double x, double *iptr)", "Splits x into a fractional part returned and an integral part stored in *iptr."),
  fn(M, "double scalbn(double x, int n)", "x multiplied by FLT_RADIX raised to the power n."),
  fn(M, "double scalbln(double x, long n)", "x multiplied by FLT_RADIX raised to the power n, with a long exponent."),
  // Power and absolute value
  fn(M, "double pow(double x, double y)", "x raised to the power y."),
  fn(M, "double sqrt(double x)", "Square root."),
  fn(M, "double cbrt(double x)", "Cube root."),
  fn(M, "double hypot(double x, double y)", "Square root of x² + y², without undue overflow."),
  fn(M, "double fabs(double x)", "Absolute value of a double."),
  // Error and gamma
  fn(M, "double erf(double x)", "Error function of x."),
  fn(M, "double erfc(double x)", "Complementary error function: 1 - erf(x), accurate for large x."),
  fn(M, "double tgamma(double x)", "Gamma function of x."),
  fn(M, "double lgamma(double x)", "Natural logarithm of the absolute value of the gamma function of x."),
  // Nearest integer
  fn(M, "double ceil(double x)", "Smallest integer value not less than x."),
  fn(M, "double floor(double x)", "Largest integer value not greater than x."),
  fn(M, "double trunc(double x)", "x rounded toward zero to an integer value."),
  fn(M, "double round(double x)", "Nearest integer value, halfway cases away from zero."),
  fn(M, "long lround(double x)", "Nearest integer as a long, halfway cases away from zero."),
  fn(M, "long long llround(double x)", "Nearest integer as a long long, halfway cases away from zero."),
  fn(M, "double rint(double x)", "x rounded to an integer value in the current rounding mode."),
  fn(M, "long lrint(double x)", "x rounded to a long in the current rounding mode."),
  fn(M, "long long llrint(double x)", "x rounded to a long long in the current rounding mode."),
  fn(M, "double nearbyint(double x)", "rint without raising the inexact floating-point exception."),
  // Remainder
  fn(M, "double fmod(double x, double y)", "Remainder of x / y with the sign of x: x - trunc(x / y) * y."),
  fn(M, "double remainder(double x, double y)", "IEEE remainder of x / y: x - n * y with n the nearest integer to x / y."),
  fn(M, "double remquo(double x, double y, int *quo)", "remainder(x, y), also storing low bits and the sign of the quotient in *quo."),
  // Manipulation
  fn(M, "double copysign(double x, double y)", "The magnitude of x with the sign of y."),
  fn(M, "double nan(const char *tagp)", "A quiet NaN; tagp selects the payload, \"\" for the default."),
  fn(M, "double nextafter(double x, double y)", "Next representable double after x toward y."),
  fn(M, "double nexttoward(double x, long double y)", "Next representable double after x toward the long double y."),
  // Maximum, minimum, positive difference and fused multiply-add
  fn(M, "double fmin(double x, double y)", "Smaller of two doubles; the number when the other is NaN."),
  fn(M, "double fmax(double x, double y)", "Larger of two doubles; the number when the other is NaN."),
  fn(M, "double fdim(double x, double y)", "Positive difference: x - y when x > y, otherwise 0."),
  fn(M, "double fma(double x, double y, double z)", "x * y + z computed with a single rounding."),
  // Classification and comparison macros
  generic("fpclassify", "int fpclassify(double x)", "FP_NAN, FP_INFINITE, FP_ZERO, FP_SUBNORMAL or FP_NORMAL."),
  generic("isfinite", "int isfinite(double x)", "non-zero when x is neither infinite nor NaN."),
  generic("isinf", "int isinf(double x)", "non-zero when x is positive or negative infinity."),
  generic("isnan", "int isnan(double x)", "non-zero when x is NaN."),
  generic("isnormal", "int isnormal(double x)", "non-zero when x is normal: not zero, subnormal, infinite or NaN."),
  generic("signbit", "int signbit(double x)", "non-zero when the sign of x is negative, -0.0 included."),
  generic("isgreater", "int isgreater(double x, double y)", "x > y without raising an exception for NaN."),
  generic("isgreaterequal", "int isgreaterequal(double x, double y)", "x >= y without raising an exception for NaN."),
  generic("isless", "int isless(double x, double y)", "x < y without raising an exception for NaN."),
  generic("islessequal", "int islessequal(double x, double y)", "x <= y without raising an exception for NaN."),
  generic("islessgreater", "int islessgreater(double x, double y)", "x < y || x > y without raising an exception for NaN."),
  generic("isunordered", "int isunordered(double x, double y)", "non-zero when x or y is NaN."),
  // Constants
  constant(M, "INFINITY", "Positive infinity (float)."),
  constant(M, "NAN", "A quiet not-a-number (float)."),
  constant(M, "HUGE_VAL", "Overflow result of double math functions."),
  constant(M, "FP_INFINITE", "fpclassify result for an infinity."),
  constant(M, "FP_NAN", "fpclassify result for NaN."),
  constant(M, "FP_NORMAL", "fpclassify result for a normal number."),
  constant(M, "FP_SUBNORMAL", "fpclassify result for a subnormal number."),
  constant(M, "FP_ZERO", "fpclassify result for zero."),
  constant(M, "M_PI", "π as a double (POSIX)."),
  constant(M, "M_E", "e, the base of natural logarithms, as a double (POSIX)."),
];
