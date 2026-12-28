#:property PublishAot=false
#:property IsAotCompatible=false

using System.Reflection;
using System.Runtime.Loader;

if (args.Length != 2 || args[1].Split("::") is not [var assemblyName, var typeName, var methodName])
{
    throw new ArgumentException("Expected a Lambda publish directory and assembly::type::method.");
}

var assemblyPath = Path.GetFullPath(Path.Combine(args[0], assemblyName + ".dll"));
var context = AssemblyLoadContext.Default;
var resolver = new AssemblyDependencyResolver(assemblyPath);
context.Resolving += (_, name) => resolver.ResolveAssemblyToPath(name) is { } path
    ? context.LoadFromAssemblyPath(path) : null;
var assembly = context.LoadFromAssemblyPath(assemblyPath);
var type = assembly.GetType(typeName, throwOnError: true)!;
var method = type.GetMethod(methodName, BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static)
    ?? throw new InvalidOperationException($"Missing public Lambda handler {args[1]}");
if (!type.IsVisible || type.IsAbstract && !method.IsStatic
    || !method.IsStatic && type.GetConstructor(Type.EmptyTypes) is null
    || method.GetParameters() is not [{ ParameterType.FullName: "Amazon.Lambda.APIGatewayEvents.APIGatewayProxyRequest" },
        { ParameterType.FullName: "Amazon.Lambda.Core.ILambdaContext" }]
    || (method.ReturnType.IsGenericType && method.ReturnType.GetGenericTypeDefinition() == typeof(Task<>)
        ? method.ReturnType.GetGenericArguments().Single().FullName : method.ReturnType.FullName)
    != "Amazon.Lambda.APIGatewayEvents.APIGatewayProxyResponse")
{
    throw new InvalidOperationException($"Invalid REST Lambda handler {args[1]}");
}
