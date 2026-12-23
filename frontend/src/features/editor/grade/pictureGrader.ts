import type { CubeLut } from "@/features/editor/grade/cubeLut";
import { FRAGMENT_SHADER, VERTEX_SHADER } from "@/features/editor/grade/gradeShader";
import { TABLE_SIZE, type GradeStage, type PictureGrade } from "@/features/editor/grade/pictureGrade";

type Size = { width: number; height: number };

/** 这张画面在画幅里怎么摆,着色器按它算暗角、颗粒和锐化的尺度。 */
export interface GradePlacement {
  /** 铺成多大(序列像素)。 */
  laidOut: Size;
  /** 暗角盖住的那一块:底图是整个画幅,别的是元素自己。 */
  vignetteOver: Size;
  /** 第几帧:颗粒每帧换一次,同一帧永远一样。 */
  frame: number;
  /** 画面是上下两半:颜色、透明度(见 scenePaint 的 `matted`)。 */
  matted?: boolean;
}

const PICTURE_UNIT = 0;
const TABLES_UNIT = 1;
const LUT_UNIT = 2;

/**
 * 给画面调色:滑杆、曲线、滤镜、暗角、颗粒、LUT,一遍着色器画完。监视器、滤镜缩略图、成片用的是同一个。
 *
 * 交回的是**同一张**画布,下一次 `apply` 就被盖掉:拿到就画,别留着。
 */
export class PictureGrader {
  private canvas: OffscreenCanvas | null = null;
  private program: GradeProgram | null = null;
  private readonly luts = new Map<string, CubeLut>();

  setLut(id: string, lut: CubeLut): void {
    this.luts.set(id, lut);
  }

  hasLut(id: string): boolean {
    return this.luts.has(id);
  }

  apply(picture: CanvasImageSource, size: Size, grade: PictureGrade, placement: GradePlacement): OffscreenCanvas {
    if (!this.canvas || !this.program || this.program.isLost) {
      this.canvas = new OffscreenCanvas(size.width, size.height);
      this.program = new GradeProgram(this.canvas);
    }
    if (this.canvas.width !== size.width) this.canvas.width = size.width;
    if (this.canvas.height !== size.height) this.canvas.height = size.height;
    this.program.draw(picture, grade, grade.lut ? this.luts.get(grade.lut) : undefined, placement);
    return this.canvas;
  }

  dispose(): void {
    this.program?.dispose();
    this.program = null;
  }
}

class GradeProgram {
  private readonly gl: WebGL2RenderingContext;
  private readonly program: WebGLProgram;
  private readonly places = new Map<string, WebGLUniformLocation | null>();
  private pictureShown?: WeakRef<VideoFrame>;
  private tablesShown: Float32Array | null = null;
  private lutShown: CubeLut | undefined;

  constructor(canvas: OffscreenCanvas) {
    const gl = canvas.getContext("webgl2", { premultipliedAlpha: false, antialias: false, depth: false });
    if (!gl) throw new Error("WebGL2 is not available");
    this.gl = gl;
    this.program = link(gl);
    gl.useProgram(this.program);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    bindTexture(gl, PICTURE_UNIT, gl.TEXTURE_2D, gl.LINEAR);
    bindTexture(gl, TABLES_UNIT, gl.TEXTURE_2D, gl.NEAREST);
    bindTexture(gl, LUT_UNIT, gl.TEXTURE_3D, gl.NEAREST);
    gl.uniform1i(this.place("picture"), PICTURE_UNIT);
    gl.uniform1i(this.place("tables"), TABLES_UNIT);
    gl.uniform1i(this.place("lut"), LUT_UNIT);
  }

  get isLost(): boolean {
    return this.gl.isContextLost();
  }

  draw(picture: CanvasImageSource, grade: PictureGrade, lut: CubeLut | undefined, { laidOut, vignetteOver, frame, matted = false }: GradePlacement): void {
    const { gl } = this;
    gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
    //: 同一个 VideoFrame 的像素不会变,多个图层可以复用纹理。画布和视频元素随时会变,必须重传。
    if (this.pictureShown?.deref() !== picture) {
      gl.activeTexture(gl.TEXTURE0 + PICTURE_UNIT);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, picture as TexImageSource);
      this.pictureShown = typeof VideoFrame !== "undefined" && picture instanceof VideoFrame ? new WeakRef(picture) : undefined;
    }
    this.showTables(grade.tables);
    this.showLut(lut);
    this.setStage("look", grade.look);
    this.setStage("manual", grade.manual);
    gl.uniform1f(this.place("sharpen"), grade.sharpen);
    gl.uniform1f(this.place("grain"), grade.grain);
    gl.uniform2f(this.place("laidOut"), laidOut.width, laidOut.height);
    gl.uniform1f(this.place("vignetteReach"), Math.hypot(vignetteOver.width, vignetteOver.height) / 2);
    gl.uniform1ui(this.place("frame"), frame);
    gl.uniform1i(this.place("matted"), matted ? 1 : 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  dispose(): void {
    this.gl.getExtension("WEBGL_lose_context")?.loseContext();
  }

  private setStage(name: string, stage: GradeStage): void {
    const { gl } = this;
    for (const key of ["contrast", "brightness", "saturation", "gamma", "vibrance", "tint", "vignette"] as const) {
      gl.uniform1f(this.place(`${name}.${key}`), stage[key]);
    }
    gl.uniform2f(this.place(`${name}.hue`), Math.cos(stage.hue), Math.sin(stage.hue));
    gl.uniform3f(this.place(`${name}.warmth`), ...stage.warmth);
  }

  private showTables(tables: Float32Array): void {
    if (this.tablesShown === tables) return;
    const { gl } = this;
    gl.activeTexture(gl.TEXTURE0 + TABLES_UNIT);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, TABLE_SIZE, tables.length / TABLE_SIZE / 4, 0, gl.RGBA, gl.FLOAT, tables);
    this.tablesShown = tables;
  }

  private showLut(lut: CubeLut | undefined): void {
    const { gl } = this;
    gl.uniform1f(this.place("lutSize"), lut?.size ?? 0);
    if (!lut || this.lutShown === lut) return;
    gl.activeTexture(gl.TEXTURE0 + LUT_UNIT);
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGBA32F, lut.size, lut.size, lut.size, 0, gl.RGBA, gl.FLOAT, lut.texels);
    gl.uniform3f(this.place("lutMin"), ...lut.domainMin);
    gl.uniform3f(this.place("lutMax"), ...lut.domainMax);
    this.lutShown = lut;
  }

  private place(name: string): WebGLUniformLocation | null {
    if (!this.places.has(name)) this.places.set(name, this.gl.getUniformLocation(this.program, name));
    return this.places.get(name)!;
  }
}

function bindTexture(gl: WebGL2RenderingContext, unit: number, target: number, filter: number): void {
  gl.activeTexture(gl.TEXTURE0 + unit);
  gl.bindTexture(target, gl.createTexture());
  gl.texParameteri(target, gl.TEXTURE_MIN_FILTER, filter);
  gl.texParameteri(target, gl.TEXTURE_MAG_FILTER, filter);
  gl.texParameteri(target, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(target, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
}

function link(gl: WebGL2RenderingContext): WebGLProgram {
  const program = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, VERTEX_SHADER], [gl.FRAGMENT_SHADER, FRAGMENT_SHADER]] as const) {
    const shader = gl.createShader(kind)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(`grade shader: ${gl.getShaderInfoLog(shader)}`);
  }
  gl.linkProgram(program);
  return program;
}
