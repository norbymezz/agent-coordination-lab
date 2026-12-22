using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Linq;
using System.Text;
using System.Text.Json;

internal static class Program
{
    private static readonly Guid PowerPointTypeLibId =
        new("91493440-5A91-11CF-8700-00AA0060263B");

    private const ushort MajorVersion = 2;
    private const ushort MinorVersion = 11;
    private const int Lcid = 0;

    private const string SourceId = "powerpoint-typelib-2-b";

    [DllImport("oleaut32.dll", PreserveSig = false)]
    private static extern void LoadRegTypeLib(
        ref Guid rguid,
        ushort wVerMajor,
        ushort wVerMinor,
        int lcid,
        out ITypeLib typeLib);

    private static int Main(string[] args)
    {
        string outputPath = args.Length > 0
            ? Path.GetFullPath(args[0])
            : Path.Combine(
                Environment.CurrentDirectory,
                "artifacts",
                "domain-discovery",
                "powerpoint-typelib",
                "technical-model.json");

        try
        {
            object model = Discover();
            string json = JsonSerializer.Serialize(
                model,
                new JsonSerializerOptions { WriteIndented = true });

            string? directory = Path.GetDirectoryName(outputPath);

            if (!string.IsNullOrEmpty(directory))
                Directory.CreateDirectory(directory);

            File.WriteAllText(
                outputPath,
                json,
                new UTF8Encoding(false));

            Console.WriteLine("POWERPOINT TYPELIB EXPLORER");
            Console.WriteLine("Estado: completed");
            Console.WriteLine($"Salida: {outputPath}");

            return 0;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("TYPELIB DISCOVERY FAILED");
            Console.Error.WriteLine($"{ex.GetType().Name}: {ex.Message}");
            return 1;
        }
    }

    private static object Discover()
    {
        Guid libraryId = PowerPointTypeLibId;

        LoadRegTypeLib(
            ref libraryId,
            MajorVersion,
            MinorVersion,
            Lcid,
            out ITypeLib typeLib);

        try
        {
            typeLib.GetLibAttr(out IntPtr libraryAttrPointer);

            TYPELIBATTR libraryAttributes;

            try
            {
                libraryAttributes =
                    Marshal.PtrToStructure<TYPELIBATTR>(
                        libraryAttrPointer);
            }
            finally
            {
                typeLib.ReleaseTLibAttr(libraryAttrPointer);
            }

            typeLib.GetDocumentation(
                -1,
                out string libraryName,
                out string libraryDescription,
                out int helpContext,
                out string helpFile);

            string libraryUri =
                @"C:\Program Files\Microsoft Office\Office15\MSPPT.OLB";

            var entities = new List<object>();
            var relationships = new List<object>();

            var entityIds = new HashSet<string>();
            var entityIdsByGuid = new Dictionary<Guid, string>();
            var entityIdsByIndex = new List<string>();

            int typeCount = typeLib.GetTypeInfoCount();

            // Primera pasada: identificar todas las entidades.
            for (int index = 0; index < typeCount; index++)
            {
                typeLib.GetTypeInfo(index, out ITypeInfo typeInfo);

                try
                {
                    typeInfo.GetTypeAttr(out IntPtr typeAttrPointer);

                    Guid typeGuid;

                    try
                    {
                        TYPEATTR attributes =
                            Marshal.PtrToStructure<TYPEATTR>(
                                typeAttrPointer);

                        typeGuid = attributes.guid;
                    }
                    finally
                    {
                        typeInfo.ReleaseTypeAttr(typeAttrPointer);
                    }

                    string typeId = typeGuid != Guid.Empty
                        ? typeGuid.ToString("D")
                        : $"index-{index}";

                    string entityId = "type-" + typeId;

                    if (!entityIds.Add(entityId))
                    {
                        entityId += "-" + index;
                        entityIds.Add(entityId);
                    }

                    entityIdsByIndex.Add(entityId);

                    if (typeGuid != Guid.Empty &&
                        !entityIdsByGuid.ContainsKey(typeGuid))
                    {
                        entityIdsByGuid.Add(typeGuid, entityId);
                    }
                }
                finally
                {
                    if (Marshal.IsComObject(typeInfo))
                        Marshal.ReleaseComObject(typeInfo);
                }
            }

            // Segunda pasada: inspeccionar entidades y relaciones.
            for (int index = 0; index < typeCount; index++)
            {
                try
                {
                    typeLib.GetTypeInfo(index, out ITypeInfo typeInfo);

                    try
                    {
                        string entityId = entityIdsByIndex[index];

                        entities.Add(
                            InspectType(typeInfo, index, entityId));

                        relationships.AddRange(
                            InspectRelationships(
                                typeInfo,
                                index,
                                entityId,
                                entityIdsByGuid));
                    }
                    finally
                    {
                        if (Marshal.IsComObject(typeInfo))
                            Marshal.ReleaseComObject(typeInfo);
                    }
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine(
                        $"Tipo {index}: {ex.GetType().Name}: {ex.Message}");
                }
            }

            var source = new
            {
                source_id = SourceId,
                uri = libraryUri,
                title = libraryName,
                media_type = "application/x-ole-type-library"
            };

            return new
            {
                domain_id = "microsoft-powerpoint",
                generated_at = DateTimeOffset.UtcNow.ToString("O"),
                sources = new[] { source },
                entities,
                relationships,
                schema_version = "1.0"
            };
        }
        finally
        {
            if (Marshal.IsComObject(typeLib))
                Marshal.ReleaseComObject(typeLib);
        }
    }

    private static object InspectType(
        ITypeInfo typeInfo,
        int index,
        string entityId)
    {
        IntPtr attrPointer;
        typeInfo.GetTypeAttr(out attrPointer);

        TYPEATTR attributes;

        try
        {
            attributes = Marshal.PtrToStructure<TYPEATTR>(attrPointer);
        }
        finally
        {
            typeInfo.ReleaseTypeAttr(attrPointer);
        }

        typeInfo.GetDocumentation(
            -1,
            out string name,
            out string documentation,
            out int helpContext,
            out string helpFile);

        string kind = TypeKindName(attributes.typekind);

        var members = new List<object>();

        for (int i = 0; i < attributes.cFuncs; i++)
        {
            try
            {
                members.Add(InspectFunction(typeInfo, i));
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(
                    $"Método {name}[{i}]: {ex.Message}");
            }
        }

        for (int i = 0; i < attributes.cVars; i++)
        {
            try
            {
                members.Add(InspectVariable(typeInfo, i));
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(
                    $"Variable {name}[{i}]: {ex.Message}");
            }
        }

        string description =
            $"COM_TYPE={kind}; GUID={attributes.guid:D}; " +
            $"TYPEFLAGS={attributes.wTypeFlags}; " +
            $"FUNCTIONS={attributes.cFuncs}; " +
            $"VARIABLES={attributes.cVars}; " +
            $"IMPLEMENTED_TYPES={attributes.cImplTypes}. " +
            documentation;

        return new
        {
            entity_id = entityId,
            name = string.IsNullOrWhiteSpace(name)
                ? $"Type_{index}"
                : name,
            kind,
            description,
            members,
            evidence = new[]
            {
                Evidence($"type:{attributes.guid:D}")
            }
        };
    }

    private static List<object> InspectRelationships(
        ITypeInfo typeInfo,
        int sourceIndex,
        string sourceEntityId,
        Dictionary<Guid, string> entityIdsByGuid)
    {

        var relationships = new List<object>();

        typeInfo.GetTypeAttr(out IntPtr attrPointer);

        TYPEATTR attributes;

        try
        {
            attributes = Marshal.PtrToStructure<TYPEATTR>(attrPointer);
        }
        finally
        {
            typeInfo.ReleaseTypeAttr(attrPointer);
        }

        if (attributes.typekind != TYPEKIND.TKIND_COCLASS)
        {
            Console.Error.WriteLine(
                $"Relaciones no clasificadas omitidas: " +
                $"origen={sourceEntityId}, " +
                $"tipo={attributes.typekind}");

            return relationships;
        }

        const string relationshipType = "implements";

        for (int i = 0; i < attributes.cImplTypes; i++)
        {
            try
            {
                typeInfo.GetRefTypeOfImplType(
                    i,
                    out int referenceHandle);

                typeInfo.GetRefTypeInfo(
                    referenceHandle,
                    out ITypeInfo referencedType);

                try
                {
                    referencedType.GetTypeAttr(
                        out IntPtr referencedAttrPointer);

                    Guid referencedGuid;

                    try
                    {
                        TYPEATTR referencedAttributes =
                            Marshal.PtrToStructure<TYPEATTR>(
                                referencedAttrPointer);

                        referencedGuid = referencedAttributes.guid;
                        Console.Error.WriteLine(
                        $"RELATION DIAGNOSTIC: " +
                        $"SOURCE={sourceEntityId}; " +
                        $"SOURCE_KIND={attributes.typekind}; " +
                        $"TARGET_GUID={referencedAttributes.guid:D}; " +
                        $"TARGET_KIND={referencedAttributes.typekind}; " +
                        $"INDEX={i}");
                        typeInfo.GetDocumentation(
                            -1,
                            out string sourceName,
                            out _,
                            out _,
                            out _
                        );

                        referencedType.GetDocumentation(
                            -1,
                            out string targetName,
                            out _,
                            out _,
                            out _
                        );

                        typeInfo.GetImplTypeFlags(
                            i,
                            out IMPLTYPEFLAGS implTypeFlags
                        );

                        Console.Error.WriteLine(
                            $"RELATION DETAIL: " +
                            $"SOURCE={sourceName}; " +
                            $"SOURCE_KIND={attributes.typekind}; " +
                            $"TARGET={targetName}; " +
                            $"TARGET_GUID={referencedAttributes.guid:D}; " +
                            $"TARGET_KIND={referencedAttributes.typekind}; " +
                            $"FLAGS={implTypeFlags}"
                        );
                    }
                    finally
                    {
                        referencedType.ReleaseTypeAttr(
                            referencedAttrPointer);
                    }

                    if (!entityIdsByGuid.TryGetValue(
                        referencedGuid,
                        out string? targetEntityId))
                    {
                        Console.Error.WriteLine(
                            $"Relación externa no incluida: " +
                            $"GUID={referencedGuid:D}, " +
                            $"origen={sourceEntityId}");

                        continue;
                    }

                    typeInfo.GetImplTypeFlags(
                        i,
                        out IMPLTYPEFLAGS comImplementationTypeFlags
                    );

                    var implementationFlags = new List<string>();

                    if (((int)comImplementationTypeFlags & (int)IMPLTYPEFLAGS.IMPLTYPEFLAG_FDEFAULT) != 0)
                        implementationFlags.Add("FDEFAULT");

                    if (((int)comImplementationTypeFlags & (int)IMPLTYPEFLAGS.IMPLTYPEFLAG_FSOURCE) != 0)
                        implementationFlags.Add("FSOURCE");

                    if (((int)comImplementationTypeFlags & (int)IMPLTYPEFLAGS.IMPLTYPEFLAG_FRESTRICTED) != 0)
                        implementationFlags.Add("FRESTRICTED");

                    if (((int)comImplementationTypeFlags & (int)IMPLTYPEFLAGS.IMPLTYPEFLAG_FDEFAULTVTABLE) != 0)
                        implementationFlags.Add("FDEFAULTVTABLE");

                    relationships.Add(new
                    {
                        relationship_id = $"rel-{sourceIndex}-{i}",
                        source_entity_id = sourceEntityId,
                        target_entity_id = targetEntityId,
                        relationship_type = relationshipType,
                        implementation_flags = implementationFlags,
                        source_index = sourceIndex,
                        implementation_index = i,
                        evidence = new[]
                        {
                            Evidence(
                                $"type:{attributes.guid:D}/" +
                                $"implemented-type:{i}")
                        }
                    });
                }
                finally
                {
                    if (Marshal.IsComObject(referencedType))
                        Marshal.ReleaseComObject(referencedType);
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(
                    $"Relación {sourceIndex}[{i}]: " +
                    $"{ex.GetType().Name}: {ex.Message}");
            }
        }

        return relationships;
    }
    private static object InspectFunction(
        ITypeInfo typeInfo,
        int index)
    {
        typeInfo.GetFuncDesc(index, out IntPtr descriptorPointer);

        try
        {
            FUNCDESC descriptor =
                Marshal.PtrToStructure<FUNCDESC>(descriptorPointer);

            typeInfo.GetDocumentation(
                descriptor.memid,
                out string name,
                out string documentation,
                out int helpContext,
                out string helpFile);

            string[] names = new string[
                Math.Max(1, descriptor.cParams + 1)];

            typeInfo.GetNames(
                descriptor.memid,
                names,
                names.Length,
                out int namesCount);

            var parameters = new List<object>();

            for (int i = 0; i < descriptor.cParams; i++)
            {
                IntPtr parameterPointer = IntPtr.Add(
                    descriptor.lprgelemdescParam,
                    i * Marshal.SizeOf<ELEMDESC>());

                ELEMDESC parameter =
                    Marshal.PtrToStructure<ELEMDESC>(parameterPointer);

                string parameterName =
                    i + 1 < namesCount &&
                    !string.IsNullOrWhiteSpace(names[i + 1])
                        ? names[i + 1]
                        : $"parameter_{i + 1}";

                PARAMFLAG flags =
                    parameter.desc.paramdesc.wParamFlags;

                bool optional =
                    (flags & PARAMFLAG.PARAMFLAG_FOPT) != 0 ||
                    (flags & PARAMFLAG.PARAMFLAG_FHASDEFAULT) != 0;

                bool input =
                    (flags & PARAMFLAG.PARAMFLAG_FIN) != 0;

                parameters.Add(new
                {
                    parameter_id = $"param-{descriptor.memid}-{i}",
                    name = parameterName,
                    type_name = DescribeType(
                        typeInfo,
                        parameter.tdesc),
                    required = input && !optional,
                    description = $"COM_PARAMFLAGS={flags}",
                    evidence = new[]
                    {
                        Evidence(
                            $"member:{descriptor.memid}/parameter:{i}")
                    }
                });
            }

            string returnType = DescribeType(
                typeInfo,
                descriptor.elemdescFunc.tdesc);

            string memberKind = descriptor.invkind.ToString();

            string memberDescription =
                $"DISPID={descriptor.memid}; " +
                $"INVOKEKIND={descriptor.invkind}; " +
                $"FUNCKIND={descriptor.funckind}; " +
                $"FUNCFLAGS={descriptor.wFuncFlags}; " +
                documentation;

            return new
            {
                member_id =
                    $"member-{descriptor.memid}-{descriptor.invkind}-{index}",
                name = string.IsNullOrWhiteSpace(name)
                    ? $"Member_{descriptor.memid}"
                    : name,
                kind = memberKind,
                description = memberDescription,
                value_type = (string?)null,
                parameters,
                return_type = returnType,
                evidence = new[]
                {
                    Evidence($"member:{descriptor.memid}")
                }
            };
        }
        finally
        {
            typeInfo.ReleaseFuncDesc(descriptorPointer);
        }
    }

    private static object InspectVariable(
        ITypeInfo typeInfo,
        int index)
    {
        typeInfo.GetVarDesc(index, out IntPtr descriptorPointer);

        try
        {
            VARDESC descriptor =
                Marshal.PtrToStructure<VARDESC>(descriptorPointer);

            typeInfo.GetDocumentation(
                descriptor.memid,
                out string name,
                out string documentation,
                out int helpContext,
                out string helpFile);

            string valueType = DescribeType(
                typeInfo,
                descriptor.elemdescVar.tdesc);

            return new
            {
                member_id = $"variable-{descriptor.memid}-{index}",
                name = string.IsNullOrWhiteSpace(name)
                    ? $"Variable_{descriptor.memid}"
                    : name,
                kind = descriptor.varkind.ToString(),
                description =
                    $"DISPID={descriptor.memid}; " +
                    $"VARKIND={descriptor.varkind}; " +
                    $"VARFLAGS={descriptor.wVarFlags}; " +
                    documentation,
                value_type = valueType,
                parameters = Array.Empty<object>(),
                return_type = (string?)null,
                evidence = new[]
                {
                    Evidence($"variable:{descriptor.memid}")
                }
            };
        }
        finally
        {
            typeInfo.ReleaseVarDesc(descriptorPointer);
        }
    }

    private static string DescribeType(
        ITypeInfo owner,
        TYPEDESC descriptor,
        int depth = 0)
    {
        if (depth > 8)
            return "TYPEDEPTH_LIMIT";

        int rawType = descriptor.vt;
        int baseTypeValue = rawType & 0x0FFF;
        int modifiers = rawType & ~0x0FFF;

        VarEnum type = (VarEnum)baseTypeValue;

        string result;

        switch (type)
        {
            case VarEnum.VT_PTR:
                result = DescribeNestedType(
                    owner,
                    descriptor.lpValue,
                    depth,
                    "PTR");
                break;

            case VarEnum.VT_SAFEARRAY:
                result = "SAFEARRAY<" +
                    DescribeNestedType(
                        owner,
                        descriptor.lpValue,
                        depth,
                        "ELEMENT") + ">";
                break;

            case VarEnum.VT_CARRAY:
                // ARRAYDESC requiere una inspección específica.
                // Por ahora conservamos el tipo sin interpretar su estructura.
                result = "CARRAY";
                break;

            case VarEnum.VT_USERDEFINED:
                result = ResolveUserDefinedType(
                    owner,
                    descriptor.lpValue);
                break;

            default:
                result = type.ToString();
                break;
        }

        if ((modifiers & 0x4000) != 0)
            result = "BYREF<" + result + ">";

        if ((modifiers & 0x2000) != 0)
            result = "ARRAY<" + result + ">";

        if ((modifiers & 0x1000) != 0)
            result = "VECTOR<" + result + ">";

        return result;
    }

    private static string DescribeNestedType(
        ITypeInfo owner,
        IntPtr pointer,
        int depth,
        string prefix)
    {
        if (pointer == IntPtr.Zero)
            return prefix + "<UNKNOWN>";

        TYPEDESC nested =
            Marshal.PtrToStructure<TYPEDESC>(pointer);

        return DescribeType(owner, nested, depth + 1);
    }

    private static string ResolveUserDefinedType(
        ITypeInfo owner,
        IntPtr reference)
    {
        int href = unchecked(
            (int)(reference.ToInt64() & 0xFFFFFFFFL));

        ITypeInfo? referenced = null;

        try
        {
            owner.GetRefTypeInfo(
                href,
                out referenced);

            referenced.GetDocumentation(
                -1,
                out string name,
                out string documentation,
                out int helpContext,
                out string helpFile);

            return string.IsNullOrWhiteSpace(name)
                ? "USERDEFINED"
                : "USERDEFINED:" + name;
        }
        catch (Exception ex)
        {
            return $"USERDEFINED:UNRESOLVED(HREFTYPE={href}, ERROR={ex.HResult:X8})";
        }
        finally
        {
            // Evitar liberar el RCW propietario si ambos son la misma instancia.
            if (referenced != null &&
                !ReferenceEquals(referenced, owner) &&
                Marshal.IsComObject(referenced))
            {
                Marshal.ReleaseComObject(referenced);
            }
        }
    }

    private static string TypeKindName(TYPEKIND kind)
    {
        return kind.ToString();
    }

    private static object Evidence(string locator)
    {
        return new
        {
            source_id = SourceId,
            locator,
            excerpt = (string?)null
        };
    }
}
